import { describe, expect, it } from "vitest";

import { classifySender, validateIncoming } from "../../src/shared/messages";

const EXT_ID = "abcdefghijklmnopabcdefghijklmnop";
const extensionPage = { id: EXT_ID, origin: `chrome-extension://${EXT_ID}`, url: `chrome-extension://${EXT_ID}/sidepanel.html` };
const gmailContentScript = { id: EXT_ID, origin: "https://mail.google.com", url: "https://mail.google.com/mail/u/0/", tab: { id: 1 } };

describe("classifySender", () => {
  it("recognizes our extension pages", () => {
    expect(classifySender(extensionPage, EXT_ID)).toBe("extension_page");
  });

  it("recognizes our content script on Gmail", () => {
    expect(classifySender(gmailContentScript, EXT_ID)).toBe("gmail_content_script");
  });

  it("rejects other extensions", () => {
    expect(classifySender({ ...extensionPage, id: "otherextensionidotherextensionid" }, EXT_ID)).toBeNull();
  });

  it("rejects our content script on a non-Gmail origin", () => {
    expect(classifySender({ ...gmailContentScript, origin: "https://mail.google.com.evil.test" }, EXT_ID)).toBeNull();
    expect(classifySender({ ...gmailContentScript, origin: "http://mail.google.com" }, EXT_ID)).toBeNull();
  });

  it("accepts our page opened in a regular tab", () => {
    expect(classifySender({ ...extensionPage, tab: { id: 3 } }, EXT_ID)).toBe("extension_page");
  });

  it("requires a tab for content-script senders", () => {
    const noTab = { ...gmailContentScript, tab: undefined };
    expect(classifySender(noTab, EXT_ID)).toBeNull();
  });

  it("falls back to url when origin is missing, and rejects garbage", () => {
    expect(classifySender({ id: EXT_ID, url: `chrome-extension://${EXT_ID}/x.html` }, EXT_ID)).toBe("extension_page");
    expect(classifySender({ id: EXT_ID, url: "not a url" }, EXT_ID)).toBeNull();
  });
});

describe("validateIncoming", () => {
  it("accepts a valid status request from an extension page", () => {
    const result = validateIncoming({ type: "radar/get-status" }, extensionPage, EXT_ID);
    expect(result).toEqual({ ok: true, message: { type: "radar/get-status" }, context: "extension_page" });
  });

  it.each([
    [null, "malformed"],
    ["radar/get-status", "malformed"],
    [{ kind: "radar/get-status" }, "malformed"],
    [{ type: 42 }, "malformed"],
    [{ type: "radar/delete-everything" }, "unknown_type"],
    [{ type: "__proto__" }, "unknown_type"],
    [{ type: "radar/get-status", extra: "field" }, "invalid_payload"],
  ])("rejects %j with %s", (raw, reason) => {
    expect(validateIncoming(raw, extensionPage, EXT_ID)).toEqual({ ok: false, reason });
  });

  it("rejects messages from untrusted senders before parsing", () => {
    expect(validateIncoming({ type: "radar/get-status" }, { id: "evil" }, EXT_ID)).toEqual({
      ok: false,
      reason: "untrusted_sender",
    });
  });

  it("enforces per-type sender allowlists", () => {
    expect(validateIncoming({ type: "radar/get-status" }, gmailContentScript, EXT_ID)).toEqual({
      ok: false,
      reason: "sender_not_allowed",
    });
  });
});
