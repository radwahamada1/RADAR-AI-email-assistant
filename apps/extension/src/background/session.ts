/**
 * RADAR session storage (service worker only).
 *
 * - Access token: chrome.storage.session (in memory, cleared when the browser closes; by default
 *   readable only from trusted extension contexts, not content scripts).
 * - Refresh token + signed-in user: chrome.storage.local (survives restarts so the user stays
 *   signed in). Refresh tokens rotate on every use; the backend revokes the whole session if an
 *   old one is replayed.
 * Google tokens never reach the extension.
 */
import { z } from "zod";

import { userSchema, type User } from "./backend";

const ACCESS_KEY = "radar.access";
const REFRESH_KEY = "radar.refresh";
const USER_KEY = "radar.user";

const accessSchema = z.object({ token: z.string().startsWith("rdr_at_"), expiresAt: z.number() });

export interface StorageAreas {
  session: chrome.storage.StorageArea;
  local: chrome.storage.StorageArea;
}

const defaultAreas = (): StorageAreas => ({ session: chrome.storage.session, local: chrome.storage.local });

export interface StoredTokens {
  accessToken: string;
  refreshToken: string;
  expiresIn: number;
  user: User;
}

export async function saveSession(tokens: StoredTokens, areas: StorageAreas = defaultAreas(), now = Date.now()): Promise<void> {
  await areas.session.set({ [ACCESS_KEY]: { token: tokens.accessToken, expiresAt: now + tokens.expiresIn * 1000 } });
  await areas.local.set({ [REFRESH_KEY]: tokens.refreshToken, [USER_KEY]: tokens.user });
}

export async function clearSession(areas: StorageAreas = defaultAreas()): Promise<void> {
  await areas.session.remove(ACCESS_KEY);
  await areas.local.remove([REFRESH_KEY, USER_KEY]);
}

/** A usable access token, or null if missing or expiring within 30 s. */
export async function getAccessToken(areas: StorageAreas = defaultAreas(), now = Date.now()): Promise<string | null> {
  const parsed = accessSchema.safeParse((await areas.session.get(ACCESS_KEY))[ACCESS_KEY]);
  if (!parsed.success || parsed.data.expiresAt - 30_000 <= now) return null;
  return parsed.data.token;
}

export async function getRefreshToken(areas: StorageAreas = defaultAreas()): Promise<string | null> {
  const value = (await areas.local.get(REFRESH_KEY))[REFRESH_KEY];
  return typeof value === "string" && value.startsWith("rdr_rt_") ? value : null;
}

export async function getUser(areas: StorageAreas = defaultAreas()): Promise<User | null> {
  const parsed = userSchema.safeParse((await areas.local.get(USER_KEY))[USER_KEY]);
  return parsed.success ? parsed.data : null;
}
