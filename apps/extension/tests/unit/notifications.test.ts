import { beforeEach, describe, expect, it, vi } from "vitest";

import { resetRefreshState } from "../../src/background/api";
import { checkReminders } from "../../src/background/notifications";
import { saveSession } from "../../src/background/session";
import { jsonResponse, memoryAreas, USER } from "./fakes";

const N = "0190f0aa-0000-7000-8000-0000000000f9";

describe("reminders", () => {
  beforeEach(() => resetRefreshState());

  it("does nothing (and makes no request) when signed out", async () => {
    const fetchImpl = vi.fn();
    expect(await checkReminders({ areas: memoryAreas(), fetchImpl: fetchImpl as unknown as typeof fetch })).toBe(0);
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("shows pending reminders once and acknowledges them", async () => {
    const areas = memoryAreas();
    await saveSession({ accessToken: "rdr_at_x", refreshToken: "rdr_rt_y", expiresIn: 900, user: USER }, areas);
    const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/notifications")) {
        return jsonResponse(200, { items: [{ id: N, kind: "task_due", title: "Deadline coming up", body: "Report is due in 3 hours.", ref_type: "task", ref_id: null, created_at: "x" }] });
      }
      if (url.endsWith("/notifications/ack")) {
        expect(JSON.parse(String(init?.body))).toEqual({ ids: [N] });
        return jsonResponse(200, { acknowledged: 1 });
      }
      throw new Error(url);
    });
    const show = vi.fn(async () => undefined);
    expect(await checkReminders({ areas, fetchImpl: fetchImpl as unknown as typeof fetch, show })).toBe(1);
    expect(show).toHaveBeenCalledWith(N, "Deadline coming up", "Report is due in 3 hours.");
    expect(fetchImpl).toHaveBeenCalledTimes(2);
  });

  it("swallows backend outages so the next alarm retries", async () => {
    const areas = memoryAreas();
    await saveSession({ accessToken: "rdr_at_x", refreshToken: "rdr_rt_y", expiresIn: 900, user: USER }, areas);
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    expect(await checkReminders({ areas, fetchImpl: fetchImpl as unknown as typeof fetch })).toBe(0);
  });
});
