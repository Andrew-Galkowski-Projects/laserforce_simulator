/** The three Help pages, in tab order; the Shell's Help menu links the same ones. */
export const HELP_TABS = [
  { path: 'whats-new', label: "What's new" },
  { path: 'to-do', label: 'To-do' },
  { path: 'how-to', label: 'How to' },
] as const;

/** A link from a Help entry to a screen of the app. */
export interface HelpLink {
  label: string;
  path: string;
}
