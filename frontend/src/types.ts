export type Route = '/presets' | '/explore' | '/library' | '/studio' | '/projects' | '/settings' | '/voices' | '/guides';
export interface SourceVideo {
  id: string; url: string; title: string; channel: string | null;
  thumbnail_url: string | null; duration: number | null; view_count: number | null;
  published_at: string | null; collected_at: string; platform: 'youtube';
  source: 'youtube_public'; description: string; warnings: string[];
  observations?: Observation[];
}
export interface Observation { collected_at: string; view_count: number | null }
export type FontKey = 'gothic' | 'bold' | 'black-han-sans' | 'do-hyeon' | 'jua';
export interface Cue { start: number; end: number; text: string }
export interface Preset {
  id: string; name: string; description: string; background: string;
  title_color: string; caption_color: string; accent: string;
  caption_y: number; font_size: number; fit: 'contain' | 'cover';
  caption_style?: 'box' | 'outline' | 'plain';
  title_style?: 'banner' | 'plain' | 'hidden';
  /** Absent means the default OS gothic font. */
  font?: FontKey;
  /** Colour for caption words wrapped in *asterisks*; absent means asterisks are ordinary text. */
  highlight_color?: string;
}
export interface Voice { id: string; name: string; language: string }
export interface Asset {
  id: string; name: string; duration: number; width: number; height: number;
  has_audio: boolean; size: number; url: string; in_use?: boolean;
  /** 'audio' for uploaded background music (width/height are 0); absent for video. */
  kind?: 'audio';
}
export interface Result {
  video_file: string; subtitles_file: string; duration: number; width: number; height: number;
  timing_mode: 'estimated' | 'tts_measured' | 'manual' | 'none'; capcut_folder: string; warnings: string[];
  poster_file?: string | null;
}
export interface JobOptions {
  project_name?: string; title?: string; script?: string; start?: number; end?: number | null;
  mute_original?: boolean; width?: number; height?: number; cues?: Cue[];
  music_asset_id?: string; music_volume?: number; original_volume?: number;
  segments?: { start: number; end: number }[];
}
export interface Job {
  id: string; status: 'queued' | 'running' | 'completed' | 'failed'; progress: number;
  message: string; error: string | null; result: Result | null;
  downloads: { video: string; subtitles: string; capcut: string; poster?: string } | null;
  created_at: string; title: string; asset_id: string;
  options?: JobOptions; preset?: Preset;
}
export interface StorageUsage {
  used_bytes: number; limit_bytes: number | null; assets: number; jobs: number; library: number;
  max_assets: number | null; max_jobs: number | null;
}
export interface Bootstrap {
  deployment_mode?: 'local' | 'web'; storage_notice?: string;
  app_name: string; version: string; platform: string; ffmpeg_ready: boolean;
  capcut_detected: boolean; capcut_dir: string | null; voices: Voice[]; voice_notice?: string | null; presets: Preset[];
  library: SourceVideo[]; projects: Job[];
  limits: { upload_mb: number; max_seconds: number }; notice: string;
  /** Local speech-to-text availability (absent on older servers). */
  asr?: { ready: boolean; model: string | null };
}
export interface ExploreResult { items: SourceVideo[]; source: string; notice: string; collected_at: string }
export interface Draft {
  reference: SourceVideo | null; asset: Asset | null; demo: boolean;
  project_name: string; title: string; script: string; start: string; end: string;
  preset_id: string; mute_original: boolean; tts_mode: 'none' | 'windows' | 'gemini'; voice_id: string;
  /** Absent means 720p. */
  quality?: '720p' | '1080p';
  /** Hand-timed captions; null/absent means the script is spread automatically. */
  cues?: Cue[] | null;
  /** Ranges of the same upload joined in order; used from two ranges up. */
  segments?: { start: number; end: number }[] | null;
  /** The user's own uploaded music; absent means none. */
  music?: Asset | null;
  /** Percent 0–100; absent means 30. */
  music_volume?: number;
  /** Percent 0–100; null/absent means automatic (100%, or 18% with a voice). */
  original_volume?: number | null;
}
export interface ActionState { busy: boolean; error: string; success: string }
