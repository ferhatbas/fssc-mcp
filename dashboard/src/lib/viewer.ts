/** Lightweight event channel for opening the file / commit / document viewer from anywhere (without passing props). The `ProjectViewers` component is connected once in App. */
export type ViewerRequest =
  | { kind: 'file'; path: string; line?: number }
  | { kind: 'commit'; sha: string }
  | { kind: 'docs' }
  | { kind: 'files' };

export const VIEWER_EVENT = 'fssc:viewer';

const emit = (detail: ViewerRequest) => window.dispatchEvent(new CustomEvent<ViewerRequest>(VIEWER_EVENT, { detail }));

export const openFile = (path: string, line?: number) => emit({ kind: 'file', path, line });
export const openCommit = (sha: string) => emit({ kind: 'commit', sha });
export const openDocs = () => emit({ kind: 'docs' });
export const openFiles = () => emit({ kind: 'files' });

/** Evidence/scenario API types (server: /api/project/*) */
export interface ScenarioItem { suite: string; name: string; line: number }
export interface ProjectFileDoc {
  path: string; size: number; truncated: boolean; lines: number; content: string; is_test: boolean;
  scenarios: ScenarioItem[]; ac_refs: string[]; summary: string;
}
export interface CommitFile { path: string; added: number | null; deleted: number | null }
export interface CommitDetail {
  sha: string; short: string; author: string; date: string; subject: string; body: string; issue: string | null;
  files: CommitFile[]; added: number; deleted: number; patch: string; truncated: boolean;
}
export interface DocEntry { path: string; size: number; mtime: number; category: string }
export interface DocsListing { project_dir: string; docs: DocEntry[]; tests: DocEntry[]; root: DocEntry[] }
export interface TreeEntry { name: string; path: string; type: 'dir' | 'file'; size?: number }
export interface TreeListing { project_dir: string; path: string; entries: TreeEntry[] }
