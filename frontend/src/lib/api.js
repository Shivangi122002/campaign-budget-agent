// All backend access goes through here. Nothing in the UI is hardcoded as a result:
// every figure shown comes from these endpoints (see code/api/server.py).
import { useCallback, useEffect, useState } from 'react';

export const API_BASE = import.meta.env.VITE_API_BASE || '';

export class ApiError extends Error {
  constructor(message, { status = 0, code = 'network_error' } = {}) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function request(path, options = {}) {
  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, options);
  } catch (e) {
    if (e.name === 'AbortError') throw e;
    throw new ApiError('Cannot reach the API. Start it with: python3 code/api/server.py', { code: 'network_error' });
  }
  let body = null;
  try {
    body = await res.json();
  } catch {
    /* non-JSON body */
  }
  if (!res.ok) {
    throw new ApiError(body?.message || `Request failed (${res.status})`, { status: res.status, code: body?.error || 'http_error' });
  }
  return body;
}

export function postJson(path, payload) {
  return request(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload ?? {}) });
}

export function useApi(path) {
  const [state, setState] = useState({ data: null, error: null, loading: Boolean(path) });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path) {
      setState({ data: null, error: null, loading: false });
      return undefined;
    }
    const ac = new AbortController();
    setState((s) => ({ ...s, loading: true, error: null }));
    request(path, { signal: ac.signal })
      .then((data) => setState({ data, error: null, loading: false }))
      .catch((error) => {
        if (error.name !== 'AbortError') setState({ data: null, error, loading: false });
      });
    return () => ac.abort();
  }, [path, tick]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { ...state, reload };
}

export const downloadUrl = (p) => `${API_BASE}${p}`;
