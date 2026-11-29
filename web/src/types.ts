export interface StepView {
  id: string;
  name: string;
  desc: string;
  kind: string;
  state: "draft" | "generating" | "preview" | "revising" | "locked";
  version_count: number;
  current_version: number;
}

export interface ArtView {
  id: string;
  kind: string;
  sha256: string;
  url: string;
}

export interface ShotView {
  id: string;
  description: string;
  dialogue: string[];
  duration: number;
}

export interface ChapterView {
  id: string;
  title: string;
  index: number;
  chars: number;
}

export interface EventView {
  chapter_id: string;
  summary: string;
  characters: string[];
  thread: string;
  emotion: string;
  est_duration: number;
}

export interface CharacterView {
  name: string;
  appearance: string;
  relations: string;
  notes: string;
}

export interface Preview {
  chapters: ChapterView[];
  events: EventView[];
  character_book: CharacterView[];
  script: string | null;
  shots: ShotView[];
  panels: ArtView[];
  export: ArtView | null;
  final: ArtView | null;
}

export interface Plan {
  summary: string;
  changes: string[];
  regenerate: boolean;
}

export interface TraceEvent {
  ts: string;
  step: string;
  event: string;
}

export interface Snapshot {
  id: string;
  mode: string;
  novel_text: string;
  cur: number;
  current_step_id: string;
  steps: StepView[];
  preview: Preview;
  pending_plan: Plan | null;
  trace: TraceEvent[];
}

export interface Plugin {
  id: string;
  capability: string;
  version: string;
  vram_gb: number;
  license: string;
}
