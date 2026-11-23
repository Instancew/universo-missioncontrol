/**
 * services/cameras.js
 * -------------------
 * Camera configuration and stream discovery client.
 * Connects to the backend discovery service (which polls MediaMTX).
 */

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8000';
export const JETSON_IP = import.meta.env.VITE_JETSON_IP || '192.168.88.251';
export const WHEP_PORT = import.meta.env.VITE_MEDIAMTX_WHEP_PORT || '8889';
export const RTSP_PORT = import.meta.env.VITE_MEDIAMTX_RTSP_PORT || '8554';
const JETSON_HTTP_URL = (import.meta.env.VITE_JETSON_HTTP_URL || `http://${JETSON_IP}:${WHEP_PORT}`).replace(/\/+$/, '');

export const JETSONS = [
  { id: 'jetson1', name: 'Jetson 1', ip: '192.168.88.10' },
  { id: 'jetson2', name: 'Jetson 2', ip: JETSON_IP }
];
export const DEFAULT_JETSON = JETSONS[1];
const JETSON_SELECTION_KEY = 'rover.activeJetson';

export function loadJetson() {
  try {
    return JETSONS.find(jetson => jetson.id === localStorage.getItem(JETSON_SELECTION_KEY)) ?? DEFAULT_JETSON;
  } catch {
    return DEFAULT_JETSON;
  }
}

export function saveJetson(jetson) {
  try {
    localStorage.setItem(JETSON_SELECTION_KEY, jetson.id);
  } catch {
    // The current session can still switch hosts.
  }
}

const SAVED_PATHS_KEY = 'rover.jetsonCameraPaths';
const savedPathsKey = jetson => jetson === DEFAULT_JETSON ? SAVED_PATHS_KEY : SAVED_PATHS_KEY + '.' + jetson.id;
const STREAM_PATH_PATTERN = /^[\w-]+(?:\/[\w-]+)*$/;

function jetsonCamera(path, name = path, type = 'auxiliary', jetson = DEFAULT_JETSON) {
  return {
    id: path,
    path,
    name,
    type,
    status: 'standby',
    rtspUrl: `rtsp://${jetson.ip}:${RTSP_PORT}/${path}`
  };
}

export const INITIAL_CAMERAS = [
  jetsonCamera('logitech1', 'Logitech 1'),
  jetsonCamera('logitech2', 'Logitech 2'),
  jetsonCamera('realsense_cam', 'RealSense RGB Feed', 'navigation'),
  jetsonCamera('camera_a', 'Camera A'),
  jetsonCamera('osmo', 'Osmo')
];

export function getJetsonHttpPlaybackUrl(path, jetson = DEFAULT_JETSON) {
  const base = jetson === DEFAULT_JETSON ? JETSON_HTTP_URL : `http://${jetson.ip}:${WHEP_PORT}`;
  if (INITIAL_CAMERAS.some(camera => camera.path === path)) return `${base}/${path}/`;
  return null;
}

const FALLBACK_CAMERAS = [
  { id: 'nav_cam', path: 'nav_cam', name: 'Navigation Cam', type: 'navigation', status: 'standby' },
  { id: 'arm_cam', path: 'arm_cam', name: 'Robotic Arm Cam', type: 'robotic', status: 'standby' },
  { id: 'science_cam', path: 'science_cam', name: 'Science Cam', type: 'science', status: 'standby' }
];

export function parseJetsonRtspPath(input, jetson = DEFAULT_JETSON) {
  const trimmed = input.trim();
  const url = new URL(trimmed.includes('://') ? trimmed : `rtsp://${trimmed}`);
  const path = url.pathname.slice(1).replace(/\/$/, '');
  if (url.protocol !== 'rtsp:' || url.hostname !== jetson.ip ||
      (url.port && url.port !== RTSP_PORT) || url.username || url.password ||
      url.search || url.hash || !STREAM_PATH_PATTERN.test(path)) {
    throw new Error(`Use a Jetson stream URL such as rtsp://${jetson.ip}:${RTSP_PORT}/logitech1.`);
  }
  return path;
}

export function loadSavedCameraPaths(jetson = DEFAULT_JETSON) {
  try {
    const paths = JSON.parse(localStorage.getItem(savedPathsKey(jetson)));
    return Array.isArray(paths)
      ? [...new Set(paths.filter(path => typeof path === 'string' && STREAM_PATH_PATTERN.test(path)))]
      : [];
  } catch {
    return [];
  }
}

export function saveCameraPaths(paths, jetson = DEFAULT_JETSON) {
  localStorage.setItem(savedPathsKey(jetson), JSON.stringify(paths));
}

export function mergeCameras(discoveredCameras, savedPaths, jetson = DEFAULT_JETSON) {
  const reportedCameras = discoveredCameras.length ? discoveredCameras : FALLBACK_CAMERAS;
  const reportedByPath = new Map(reportedCameras.map(cam => [cam.path || cam.id, cam]));
  const cameras = new Map();
  for (const preset of INITIAL_CAMERAS) {
    cameras.set(preset.path, { ...jetsonCamera(preset.path, preset.name, preset.type, jetson), ...reportedByPath.get(preset.path), name: preset.name });
    reportedByPath.delete(preset.path);
  }
  for (const [path, cam] of reportedByPath) {
    cameras.set(path, cam);
  }
  for (const path of savedPaths) {
    cameras.set(path, { ...jetsonCamera(path, path, 'auxiliary', jetson), ...cameras.get(path) });
  }
  return [...cameras.values()];
}

export async function fetchAvailableCameras(jetson = DEFAULT_JETSON) {
  try {
    const res = await fetch(`${BACKEND_URL}/api/cameras?jetson=${jetson.id}`, { signal: AbortSignal.timeout(3000) });
    if (res.ok) {
      const data = await res.json();
      if (Array.isArray(data) && data.length > 0) {
        return data;
      }
    }
  } catch (err) {
    console.debug("[Cameras] Using fallback camera configurations:", err.message);
  }
  return [];
}

export const getCameraTypeColor = (type) => {
  switch (type) {
    case "navigation":
      return "text-cyber-cyan border-cyber-cyan/30 bg-cyber-cyan/10";
    case "science":
      return "text-cyber-amber border-cyber-amber/30 bg-cyber-amber/10";
    case "robotic":
      return "text-purple-400 border-purple-500/30 bg-purple-500/10";
    default:
      return "text-slate-400 border-slate-700/35 bg-slate-800/20";
  }
};
