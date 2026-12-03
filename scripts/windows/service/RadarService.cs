// RADAR Backend â€” Windows service host (no Docker, no third-party wrapper).
//
// Compiled by scripts\windows\service.ps1 with the C# compiler that ships with Windows
// (.NET Framework 4.x csc.exe) and registered with the Service Control Manager.
//
// What it does, all without a console window:
//   1. loads <repo>\.env into the environment of the processes it starts (like start.ps1);
//   2. starts PostgreSQL (pg_ctl, port 5433, localhost only) and keeps it running;
//   3. applies database migrations (alembic upgrade head);
//   4. starts and supervises the API (uvicorn on 127.0.0.1:8000) and the worker:
//      a process that exits is restarted with backoff (2 s doubling to 60 s while it keeps
//      crashing), and the API is restarted if /api/v1/health stops answering;
//   5. on stop/shutdown: stops API and worker, then PostgreSQL (fast mode, data is safe).
// If the host itself fails, Windows' service recovery (set by service.ps1) restarts it.
//
// Logs (UTF-8, appended): <root>\logs\service.log, api.log, worker.log, postgres.log.
// PID files <root>\run\api.pid / worker.pid keep check.ps1 working.

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.ServiceProcess;
using System.Text;
using System.Threading;

/// A Windows job object with KILL_ON_JOB_CLOSE: processes assigned to it (and their children)
/// end when the last handle closes, i.e. when the host process exits, even if it crashes.
static class Job
{
    [StructLayout(LayoutKind.Sequential)]
    struct BasicLimit
    {
        public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass, SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct IoCounters { public ulong a, b, c, d, e, f; }

    [StructLayout(LayoutKind.Sequential)]
    struct ExtendedLimit
    {
        public BasicLimit Basic;
        public IoCounters Io;
        public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr CreateJobObject(IntPtr attributes, string name);

    [DllImport("kernel32.dll")]
    static extern bool SetInformationJobObject(IntPtr job, int infoClass, ref ExtendedLimit info, uint length);

    [DllImport("kernel32.dll")]
    static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);

    const int ExtendedLimitInformation = 9;
    const uint KillOnJobClose = 0x2000;
    static readonly IntPtr handle = Create();

    static IntPtr Create()
    {
        IntPtr h = CreateJobObject(IntPtr.Zero, null);
        if (h == IntPtr.Zero) return h;
        var info = new ExtendedLimit();
        info.Basic.LimitFlags = KillOnJobClose;
        SetInformationJobObject(h, ExtendedLimitInformation, ref info, (uint)Marshal.SizeOf(typeof(ExtendedLimit)));
        return h; // intentionally never closed: it closes when the host process ends
    }

    public static void Assign(Process p)
    {
        if (handle != IntPtr.Zero) AssignProcessToJobObject(handle, p.Handle);
    }
}

public sealed class RadarService : ServiceBase
{
    public const string Name = "RadarBackend";

    readonly string repo, root, logDir, runDir, tmpDir, pgBin, pgData, venvPy, backendDir;
    const int PgPort = 5433;
    const string HealthUrl = "http://127.0.0.1:8000/api/v1/health";
    readonly object logLock = new object();
    readonly ManualResetEvent stopEvent = new ManualResetEvent(false);
    Dictionary<string, string> env;
    Supervised api, worker;
    Thread main;
    volatile bool stopping;

    public RadarService(string repoPath, string rootPath)
    {
        ServiceName = Name;
        CanStop = true;
        CanShutdown = true;
        AutoLog = true;
        repo = Path.GetFullPath(repoPath);
        // Data root: given by service.ps1 (--root); older installs keep it next to the repository.
        root = rootPath != null ? Path.GetFullPath(rootPath) : Path.GetDirectoryName(repo);
        logDir = Path.Combine(root, "logs");
        runDir = Path.Combine(root, "run");
        tmpDir = Path.Combine(root, "tmp");
        pgBin = Path.Combine(root, @"tools\pgsql\bin");
        pgData = Path.Combine(root, @"data\pg");
        venvPy = Path.Combine(repo, @".venv\Scripts\python.exe");
        backendDir = Path.Combine(repo, "backend");
    }

    // --- logging ----------------------------------------------------------------------------

    public void Log(string message)
    {
        lock (logLock)
        {
            try
            {
                Directory.CreateDirectory(logDir);
                File.AppendAllText(Path.Combine(logDir, "service.log"),
                    DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss.fffZ") + " " + message + Environment.NewLine,
                    new UTF8Encoding(false));
            }
            catch { /* logging must never stop the service */ }
        }
    }

    /// Earlier manual runs wrote logs with PowerShell's Tee-Object (UTF-16). Keep them aside so
    /// the service's UTF-8 lines are not appended to a UTF-16 file.
    void RotateLegacyLog(string name)
    {
        string path = Path.Combine(logDir, name);
        try
        {
            if (!File.Exists(path)) return;
            byte[] head = new byte[2];
            using (var f = File.OpenRead(path)) { if (f.Read(head, 0, 2) < 2) return; }
            bool utf16 = head[0] == 0xFF && head[1] == 0xFE;
            bool big = new FileInfo(path).Length > 50L * 1024 * 1024;
            if (!utf16 && !big) return;
            string target = Path.Combine(logDir, Path.GetFileNameWithoutExtension(name) + "." +
                DateTime.UtcNow.ToString("yyyyMMddHHmmss") + (utf16 ? ".utf16" : "") + ".log");
            File.Move(path, target);
            Log("rotated " + name + " -> " + Path.GetFileName(target));
        }
        catch (Exception e) { Log("could not rotate " + name + ": " + e.Message); }
    }

    // --- environment ------------------------------------------------------------------------

    static Dictionary<string, string> ReadDotEnv(string file)
    {
        var values = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        if (!File.Exists(file)) return values;
        foreach (string raw in File.ReadAllLines(file, Encoding.UTF8))
        {
            string t = raw.Trim();
            if (t.Length == 0 || t.StartsWith("#")) continue;
            int i = t.IndexOf('=');
            if (i < 1) continue;
            string k = t.Substring(0, i).Trim();
            string v = t.Substring(i + 1).Trim();
            if (v.Length >= 2 && ((v[0] == '"' && v[v.Length - 1] == '"') || (v[0] == '\'' && v[v.Length - 1] == '\'')))
                v = v.Substring(1, v.Length - 2);
            values[k] = v;
        }
        return values;
    }

    Dictionary<string, string> BuildEnvironment()
    {
        var e = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (System.Collections.DictionaryEntry d in Environment.GetEnvironmentVariables())
            e[(string)d.Key] = (string)d.Value;
        // Same as Use-RadarEnvironment in common.ps1: everything stays under <root>.
        Directory.CreateDirectory(tmpDir);
        e["TEMP"] = tmpDir;
        e["TMP"] = tmpDir;
        e["PYTHONUTF8"] = "1";
        e["PYTHONDONTWRITEBYTECODE"] = "1";
        e["PYTHONUNBUFFERED"] = "1"; // log lines appear immediately
        e["PATH"] = pgBin + ";" + (e.ContainsKey("PATH") ? e["PATH"] : "");
        foreach (var kv in ReadDotEnv(Path.Combine(repo, ".env"))) e[kv.Key] = kv.Value;
        return e;
    }

    ProcessStartInfo Info(string file, string args, string cwd)
    {
        var psi = new ProcessStartInfo(file, args)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            WorkingDirectory = cwd,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };
        psi.EnvironmentVariables.Clear();
        foreach (var kv in env) psi.EnvironmentVariables[kv.Key] = kv.Value;
        return psi;
    }

    /// Run a short command to completion, logging its output. Returns the exit code.
    int RunOnce(string label, string file, string args, string cwd, int timeoutMs)
    {
        try
        {
            using (var p = new Process { StartInfo = Info(file, args, cwd) })
            {
                var output = new StringBuilder();
                p.OutputDataReceived += (s, a) => { if (a.Data != null) lock (output) output.AppendLine(a.Data); };
                p.ErrorDataReceived += (s, a) => { if (a.Data != null) lock (output) output.AppendLine(a.Data); };
                p.Start();
                p.BeginOutputReadLine();
                p.BeginErrorReadLine();
                if (!p.WaitForExit(timeoutMs)) { KillTree(p.Id); Log(label + ": timed out"); return -1; }
                p.WaitForExit();
                string text = output.ToString().Trim();
                if (text.Length > 0) Log(label + ": " + text.Replace(Environment.NewLine, " | "));
                return p.ExitCode;
            }
        }
        catch (Exception e) { Log(label + ": " + e.Message); return -1; }
    }

    static void KillTree(int pid)
    {
        try
        {
            var p = Process.Start(new ProcessStartInfo("taskkill.exe", "/T /F /PID " + pid)
            { UseShellExecute = false, CreateNoWindow = true });
            if (p != null) p.WaitForExit(15000);
        }
        catch { }
    }

    // --- PostgreSQL ---------------------------------------------------------------------------

    string PgCtl { get { return Path.Combine(pgBin, "pg_ctl.exe"); } }

    bool PgRunning()
    {
        // Quiet: called every 30 s. Problems are logged by EnsurePg().
        try
        {
            var psi = new ProcessStartInfo(PgCtl, "status -D \"" + pgData + "\"")
            { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = root, RedirectStandardOutput = true, RedirectStandardError = true };
            using (var p = Process.Start(psi))
            {
                p.StandardOutput.ReadToEnd();
                p.StandardError.ReadToEnd();
                if (!p.WaitForExit(15000)) { KillTree(p.Id); return false; }
                return p.ExitCode == 0;
            }
        }
        catch { return false; }
    }

    bool EnsurePg()
    {
        if (PgRunning()) return true;
        Log("starting PostgreSQL");
        // pg_ctl drops administrative rights itself; the database only listens on localhost.
        string args = "start -w -t 60 -D \"" + pgData + "\" -l \"" + Path.Combine(logDir, "postgres.log") +
                      "\" -o \"-p " + PgPort + " -c listen_addresses=127.0.0.1\"";
        // Not RunOnce: pg_ctl's own output is in postgres.log, and its child (postgres) must not
        // keep our redirected pipes open.
        try
        {
            var psi = new ProcessStartInfo(PgCtl, args) { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = root };
            psi.EnvironmentVariables.Clear();
            foreach (var kv in env) psi.EnvironmentVariables[kv.Key] = kv.Value;
            using (var p = Process.Start(psi)) { p.WaitForExit(90000); }
        }
        catch (Exception e) { Log("pg_ctl start failed: " + e.Message); }
        bool ok = PgRunning();
        Log(ok ? "PostgreSQL running on 127.0.0.1:" + PgPort : "PostgreSQL did not start (see postgres.log)");
        return ok;
    }

    void StopPg()
    {
        if (!PgRunning()) return;
        RunOnce("pg_ctl stop", PgCtl, "stop -D \"" + pgData + "\" -m fast -w -t 60", root, 90000);
    }

    // --- supervised processes -------------------------------------------------------------------

    sealed class Supervised
    {
        readonly RadarService svc;
        public readonly string Name;
        readonly string args;
        StreamWriter log;
        public Process Proc;
        public DateTime StartedAt;
        int delayS = 2;
        DateTime nextStart = DateTime.MinValue;
        public int HealthFailures;

        public Supervised(RadarService svc, string name, string args) { this.svc = svc; Name = name; this.args = args; }

        void Write(string line)
        {
            if (line == null) return;
            lock (this)
            {
                try { if (log != null) { log.WriteLine(line); log.Flush(); } } catch { }
            }
        }

        public bool Running { get { try { return Proc != null && !Proc.HasExited; } catch { return false; } } }

        public void Start()
        {
            lock (this)
            {
                if (log == null)
                    log = new StreamWriter(new FileStream(Path.Combine(svc.logDir, Name + ".log"), FileMode.Append,
                        FileAccess.Write, FileShare.ReadWrite | FileShare.Delete), new UTF8Encoding(false));
            }
            var p = new Process { StartInfo = svc.Info(svc.venvPy, args, svc.backendDir), EnableRaisingEvents = true };
            p.OutputDataReceived += (s, a) => Write(a.Data);
            p.ErrorDataReceived += (s, a) => Write(a.Data);
            p.Start();
            // Tie the process to the host: if the host dies for any reason, Windows kills it,
            // so a restarted service never finds an orphan holding port 8000.
            Job.Assign(p);
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            Proc = p;
            StartedAt = DateTime.UtcNow;
            HealthFailures = 0;
            try { File.WriteAllText(Path.Combine(svc.runDir, Name + ".pid"), p.Id.ToString()); } catch { }
            svc.Log(Name + " started (pid " + p.Id + ")");
        }

        /// Called every few seconds: restart a process that exited, with backoff.
        public void Tick()
        {
            if (svc.stopping || Running) return;
            if (Proc != null)
            {
                int code = -1;
                try { code = Proc.ExitCode; } catch { }
                bool quick = (DateTime.UtcNow - StartedAt).TotalSeconds < 60;
                delayS = quick ? Math.Min(delayS * 2, 60) : 2;
                nextStart = DateTime.UtcNow.AddSeconds(delayS);
                svc.Log(Name + " exited (code " + code + "); restarting in " + delayS + " s");
                try { Proc.Dispose(); } catch { }
                Proc = null;
            }
            if (DateTime.UtcNow < nextStart) return;
            try { Start(); }
            catch (Exception e)
            {
                svc.Log(Name + " could not start: " + e.Message);
                nextStart = DateTime.UtcNow.AddSeconds(Math.Min(delayS *= 2, 60));
            }
        }

        public void Stop()
        {
            if (Running) { svc.Log("stopping " + Name); KillTree(Proc.Id); }
            try { File.Delete(Path.Combine(svc.runDir, Name + ".pid")); } catch { }
            lock (this) { try { if (log != null) log.Dispose(); } catch { } log = null; }
        }
    }

    /// A process left over from an earlier run (PID file) that still is the RADAR API/worker.
    /// Its command line is checked, so a reused PID never kills something unrelated.
    void KillStale(string name, string marker)
    {
        string file = Path.Combine(runDir, name + ".pid");
        try
        {
            if (!File.Exists(file)) return;
            int pid;
            if (!int.TryParse(File.ReadAllText(file).Trim(), out pid)) return;
            using (var q = new System.Management.ManagementObjectSearcher(
                "SELECT CommandLine FROM Win32_Process WHERE ProcessId = " + pid))
            {
                foreach (System.Management.ManagementObject o in q.Get())
                {
                    string cmd = (o["CommandLine"] as string) ?? "";
                    if (cmd.IndexOf(marker, StringComparison.OrdinalIgnoreCase) >= 0)
                    {
                        Log("stopping leftover " + name + " (pid " + pid + ") from an earlier run");
                        KillTree(pid);
                    }
                }
            }
        }
        catch (Exception e) { Log("could not check leftover " + name + ": " + e.Message); }
    }

    bool Healthy()
    {
        try
        {
            var req = (HttpWebRequest)WebRequest.Create(HealthUrl);
            req.Timeout = 5000;
            req.Proxy = null;
            using (var resp = (HttpWebResponse)req.GetResponse()) return (int)resp.StatusCode == 200;
        }
        catch { return false; }
    }

    // --- service lifecycle ------------------------------------------------------------------------

    protected override void OnStart(string[] args)
    {
        // Return quickly to the Service Control Manager; the real work runs on its own thread.
        main = new Thread(Supervise) { IsBackground = true, Name = "radar-supervisor" };
        main.Start();
    }

    void Supervise()
    {
        try
        {
            Directory.CreateDirectory(logDir);
            Directory.CreateDirectory(runDir);
            RotateLegacyLog("api.log");
            RotateLegacyLog("worker.log");
            Log("RADAR Backend service starting (repo: " + repo + ", user: " + Environment.UserName + ")");
            env = BuildEnvironment();
            if (!File.Exists(venvPy)) throw new InvalidOperationException("Python environment missing: run setup.ps1");

            while (!stopping && !EnsurePg())
                if (stopEvent.WaitOne(15000)) return;

            while (!stopping)
            {
                int code = RunOnce("migrations", venvPy, "-m alembic upgrade head", backendDir, 300000);
                if (code == 0) break;
                Log("migrations failed (exit " + code + "); retrying in 30 s");
                if (stopEvent.WaitOne(30000)) return;
            }
            if (stopping) return;

            KillStale("api", "app.main:create_app");
            KillStale("worker", "app.workers");
            api = new Supervised(this, "api",
                "-m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --no-server-header");
            worker = new Supervised(this, "worker", "-m app.workers");
            api.Start();
            worker.Start();

            DateTime nextHealth = DateTime.UtcNow.AddSeconds(45), nextPg = DateTime.UtcNow.AddSeconds(30);
            while (!stopEvent.WaitOne(3000))
            {
                api.Tick();
                worker.Tick();
                if (DateTime.UtcNow >= nextPg)
                {
                    nextPg = DateTime.UtcNow.AddSeconds(30);
                    if (!PgRunning()) { Log("PostgreSQL is not running; starting it again"); EnsurePg(); }
                }
                if (DateTime.UtcNow >= nextHealth && api.Running && (DateTime.UtcNow - api.StartedAt).TotalSeconds > 45)
                {
                    nextHealth = DateTime.UtcNow.AddSeconds(30);
                    if (Healthy()) api.HealthFailures = 0;
                    else if (++api.HealthFailures >= 3)
                    {
                        Log("api not answering " + HealthUrl + " (3 checks); restarting it");
                        KillTree(api.Proc.Id); // Tick() restarts it
                    }
                }
            }
        }
        catch (Exception e)
        {
            Log("fatal: " + e);
            // A non-zero exit lets Windows' recovery settings restart the whole service.
            ExitCode = 1;
            new Thread(() => { try { Stop(); } catch { } }).Start();
        }
    }

    protected override void OnStop() { Shutdown("stop"); }

    protected override void OnShutdown() { Shutdown("system shutdown"); }

    void Shutdown(string why)
    {
        stopping = true;
        // Only valid while the Service Control Manager is waiting on us (not in console mode).
        try { RequestAdditionalTime(120000); } catch (InvalidOperationException) { }
        Log("RADAR Backend service stopping (" + why + ")");
        stopEvent.Set();
        if (main != null) main.Join(10000);
        if (api != null) api.Stop();
        if (worker != null) worker.Stop();
        if (env != null) StopPg();
        Log("RADAR Backend service stopped");
    }

    // --- entry point ------------------------------------------------------------------------------

    public static int Main(string[] args)
    {
        string repoPath = null, rootPath = null;
        bool console = false;
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == "--repo" && i + 1 < args.Length) repoPath = args[++i];
            else if (args[i] == "--root" && i + 1 < args.Length) rootPath = args[++i];
            else if (args[i] == "--console") console = true;
        }
        if (repoPath == null)
        {
            Console.Error.WriteLine("usage: RadarService.exe --repo <path to RADAR repository> [--root <data folder>] [--console]");
            return 2;
        }
        var svc = new RadarService(repoPath, rootPath);
        if (console)
        {
            // Debug mode: run in the foreground until Ctrl+C, or until <root>\run\service-console.stop
            // appears (lets scripts stop it without a keyboard).
            string stopFile = Path.Combine(svc.runDir, "service-console.stop");
            try { File.Delete(stopFile); } catch { }
            var quit = new ManualResetEvent(false);
            Console.CancelKeyPress += (s, e) => { e.Cancel = true; quit.Set(); };
            svc.OnStart(args);
            Console.WriteLine("RADAR Backend running in console mode; Ctrl+C (or create " + stopFile + ") to stop.");
            while (!quit.WaitOne(1000)) if (File.Exists(stopFile)) break;
            try { File.Delete(stopFile); } catch { }
            svc.OnStop();
            return 0;
        }
        Run(svc);
        return 0;
    }
}

