export type ApplicationStatus =
  | "saved"
  | "applied"
  | "online_assessment"
  | "phone_screen"
  | "interview"
  | "offer"
  | "rejected"
  | "ghosted"
  | "accepted";

export interface Tag {
  id: number;
  name: string;
  color: string | null;
}

export interface TagWithCount extends Tag {
  application_count: number;
}

export type SortField =
  | "updated"
  | "created"
  | "company"
  | "title"
  | "status"
  | "date_applied";

export interface SavedViewConfig {
  status: ApplicationStatus | null;
  search: string;
  tag_ids: number[];
  sort: SortField;
  direction: "asc" | "desc";
}

export interface SavedView {
  id: number;
  name: string;
  config: SavedViewConfig;
  created_at: string;
}

export type BulkEditPayload =
  | { ids: number[]; action: "set_status"; status: ApplicationStatus }
  | { ids: number[]; action: "add_tags" | "remove_tags"; tag_ids: number[] }
  | { ids: number[]; action: "delete" };

export interface Application {
  id: number;
  company: string;
  title: string;
  location: string | null;
  url: string | null;
  source: string | null;
  salary: string | null;
  status: ApplicationStatus;
  description: string | null;
  skills: string | null;
  notes: string | null;
  contact_email: string | null;
  job_id: string | null;
  date_applied: string | null;
  tags: Tag[];
  created_at: string;
  updated_at: string;
}

export interface FollowUpReminder extends Application {
  days_waiting: number;
  /** The follow-up window (days) for this application's stage. */
  threshold_days: number;
}

export interface DuplicateGroup {
  company: string;
  reason: string;
  applications: Application[];
}

export interface DismissedDuplicate {
  low_id: number;
  high_id: number;
  created_at: string;
  applications: Application[];
}

export interface StatusEvent {
  id: number;
  from_status: ApplicationStatus | null;
  to_status: ApplicationStatus | null;
  note: string | null;
  source: "manual" | "email" | "system";
  created_at: string;
}

export interface EmailActivity {
  id: number;
  kind: "suggestion" | "processed_email" | string;
  subject: string | null;
  sender: string | null;
  snippet: string | null;
  summary: string | null;
  suggestion_status: SuggestionStatusType | null;
  is_job_related: boolean | null;
  created_at: string;
}

export interface ApplicationDetail extends Application {
  events: StatusEvent[];
  related_emails: EmailActivity[];
}

export interface ParsedJob {
  company: string | null;
  title: string | null;
  location: string | null;
  url: string | null;
  salary: string | null;
  source: string | null;
  description: string | null;
  skills: string[];
}

export type ResearchField =
  | "title"
  | "location"
  | "salary"
  | "skills"
  | "description"
  | "url";

export interface ResearchFieldDiff {
  field: ResearchField;
  current: string | null;
  proposed: string;
  overwrites: boolean;
}

export interface ResearchProposal {
  source_url: string;
  fields: Partial<Record<ResearchField, string | null>>;
  diff: ResearchFieldDiff[];
}

export interface LLMProvider {
  id: number;
  name: string;
  provider: string;
  model: string;
  api_base: string | null;
  is_active: boolean;
  has_api_key: boolean;
  created_at: string;
}

export type EmailAuthType = "password" | "oauth_google" | "oauth_microsoft";

export interface EmailAccount {
  id: number;
  name: string;
  imap_host: string;
  imap_port: number;
  username: string;
  use_ssl: boolean;
  folder: string;
  active: boolean;
  auth_type: EmailAuthType;
  // Instant sync: IMAP IDLE watches the folder and syncs as mail arrives.
  instant_sync: boolean;
  // Secrets never leave the backend; these only say whether one is stored.
  has_password: boolean;
  has_oauth_client_secret: boolean;
  has_oauth_token: boolean;
  last_synced_at: string | null;
  created_at: string;
}

export type SuggestionKind =
  | "status_change"
  | "new_application"
  | "note"
  | "interview_time";
export type SuggestionStatusType = "pending" | "approved" | "rejected";

export interface Suggestion {
  id: number;
  application_id: number | null;
  kind: SuggestionKind;
  status: SuggestionStatusType;
  suggested_status: ApplicationStatus | null;
  summary: string | null;
  confidence: number | null;
  company: string | null;
  title: string | null;
  email_subject: string | null;
  email_sender: string | null;
  email_snippet: string | null;
  email_date: string | null;
  created_at: string;
  /** Set for interview_time suggestions: the times to choose from. */
  proposed_interviews?: ProposedInterview[];
}

export interface SuggestionApprovePayload {
  company?: string | null;
  title?: string | null;
  suggested_status?: ApplicationStatus | null;
}

export interface AppSettings {
  email_poll_interval_seconds: number;
  auto_apply_suggestions: boolean;
  min_suggestion_confidence: number;
  follow_up_days: number;
  hidden_board_statuses: ApplicationStatus[];
  /** Explicit per-stage windows; stages left out use follow_up_days. */
  follow_up_days_by_status: Partial<Record<ApplicationStatus, number>>;
  auto_ghost_enabled: boolean;
  auto_ghost_days: number;
  resume_text: string;
}

export type AppSettingsUpdate = Partial<
  Omit<AppSettings, "follow_up_days_by_status">
> & {
  /** Merged server-side; null clears a stage back to follow_up_days. */
  follow_up_days_by_status?: Partial<Record<ApplicationStatus, number | null>>;
};

export interface DigestChange {
  application_id: number;
  company: string;
  title: string;
  from_status: ApplicationStatus | null;
  to_status: ApplicationStatus | null;
  source: "manual" | "email" | "system";
  created_at: string;
}

export interface Digest {
  period_start: string;
  period_end: string;
  new_applications: number;
  status_changes: number;
  online_assessments: number;
  phone_screens: number;
  interviews: number;
  offers: number;
  newly_ghosted: number;
  pending_review: number;
  follow_ups_due: number;
  recent_changes: DigestChange[];
}

export interface SyncStarted {
  ok: boolean;
  started: boolean;
  message: string;
}

export interface SyncProgress {
  running: boolean;
  account_id: number | null;
  account_name: string | null;
  phase: string;
  current: number;
  total: number;
  message: string;
  stalled: boolean;
  idle_seconds: number;
  /** Count of syncs that have ended; changes once per finished run. */
  finished: number;
}

export interface UpdateStatus {
  current_version: string;
  latest_version: string | null;
  update_available: boolean;
  release_url: string;
  notes: string;
  published_at: string | null;
  supported: boolean;
  reason: string | null;
  staged_version: string | null;
  phase: "idle" | "checking" | "downloading" | "verifying" | "ready" | "error";
  message: string;
  percent: number;
  busy: boolean;
  error: string | null;
}

export interface HealthStatus {
  status: string;
  version?: string;
  llm: {
    configured: boolean;
    name: string | null;
    provider: string | null;
    model: string | null;
  };
  email: {
    accounts: number;
    active: number;
    last_synced_at: string | null;
  };
  sync: SyncProgress;
}

export interface AnalyticsFunnelStep {
  stage: string;
  label: string;
  count: number;
  rate: number;
  conversion: number | null;
}

export interface AnalyticsStageCount {
  stage: ApplicationStatus;
  count: number;
}

export interface AnalyticsGroupRow {
  submitted: number;
  response_rate: number;
  oa_rate: number;
  interview_rate: number;
  offer_rate: number;
  assessments: number;
  interviews: number;
  offers: number;
}

export interface AnalyticsSourceRow extends AnalyticsGroupRow {
  source: string;
  low_sample?: boolean;
}

export type AnalyticsRange = "30d" | "90d" | "365d" | "all";

export interface AnalyticsStageTime {
  stage: ApplicationStatus;
  label: string;
  n: number;
  median_days: number | null;
  avg_days: number | null;
}

export interface AnalyticsSalaryBucket {
  min: number;
  max: number;
  count: number;
}

export interface AnalyticsSalary {
  parsed_count: number;
  unparseable_count: number;
  missing_count: number;
  median: number | null;
  mean: number | null;
  min: number | null;
  max: number | null;
  p25: number | null;
  p75: number | null;
  distribution: AnalyticsSalaryBucket[];
}

export interface AnalyticsCompanyRow extends AnalyticsGroupRow {
  company: string;
}

export interface Analytics {
  total: number;
  submitted: number;
  active: number;
  status_counts: Record<ApplicationStatus, number>;
  response_count: number;
  oa_count: number;
  interview_count: number;
  offer_count: number;
  ghost_count: number;
  response_rate: number;
  oa_rate: number;
  interview_rate: number;
  offer_rate: number;
  ghost_rate: number;
  avg_days_to_response: number | null;
  avg_days_to_oa: number | null;
  avg_days_to_interview: number | null;
  avg_days_to_offer: number | null;
  funnel: AnalyticsFunnelStep[];
  rejection_by_stage: AnalyticsStageCount[];
  by_source: AnalyticsSourceRow[];
  by_company: AnalyticsCompanyRow[];
  over_time: { week: string; count: number }[];
  range: AnalyticsRange;
  range_start: string | null;
  median_days_to_response: number | null;
  stage_funnel: AnalyticsFunnelStep[];
  time_in_stage: AnalyticsStageTime[];
  source_min_sample: number;
  source_effectiveness: AnalyticsSourceRow[];
  salary: AnalyticsSalary | null;
}

// ---- Contacts ----
export interface Contact {
  id: number;
  name: string;
  email: string | null;
  phone: string | null;
  company: string | null;
  role: string | null;
  linkedin: string | null;
  notes: string | null;
  created_at: string;
  application_count: number;
}

export interface ContactLinkedApplication {
  application_id: number;
  company: string;
  title: string;
  status: ApplicationStatus;
  relationship: string;
}

export interface ContactDetail extends Contact {
  applications: ContactLinkedApplication[];
}

export interface ContactPage {
  items: Contact[];
  total: number;
  limit: number;
  offset: number;
}

export type ContactInput = Partial<
  Pick<Contact, "name" | "email" | "phone" | "company" | "role" | "linkedin" | "notes">
>;

export interface ApplicationContact {
  contact: Contact;
  relationship: string;
}

export interface ContactSuggestion {
  email: string;
  name: string;
  company: string | null;
  relationship: string;
  application_ids: number[];
  existing_contact_id: number | null;
}

export interface FollowUpDraft {
  to: string | null;
  subject: string;
  body: string;
  source: "llm" | "template";
  note: string | null;
}

// ---- Interviews ----
export type InterviewKind =
  | "phone"
  | "video"
  | "onsite"
  | "technical"
  | "behavioral"
  | "final"
  | "other";

export interface Interview {
  id: number;
  application_id: number;
  /** An instant (UTC); `timezone` is the zone to show it in. */
  scheduled_at: string;
  timezone: string;
  duration_minutes: number;
  kind: InterviewKind;
  location: string | null;
  video_link: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface UpcomingInterview extends Interview {
  company: string;
  title: string;
}

export interface InterviewInput {
  scheduled_at: string;
  timezone: string;
  duration_minutes: number;
  kind: InterviewKind;
  location: string | null;
  video_link: string | null;
  notes: string | null;
}

/** A time found in an email; nothing exists until the user confirms it. */
export interface ProposedInterview {
  /** Wall-clock time as written, e.g. "2026-03-10T14:00:00" (no zone). */
  local: string;
  timezone: string | null;
  scheduled_at: string | null;
  duration_minutes: number | null;
  kind: string | null;
  video_link: string | null;
}

// ---- Resume tailoring ----
export interface BulletSuggestion {
  original: string;
  suggested: string;
}

export interface ResumeTailoring {
  /** "keywords" = deterministic gap report only (no AI, or the AI failed). */
  source: "llm" | "keywords";
  matched_keywords: string[];
  missing_keywords: string[];
  bullet_suggestions: BulletSuggestion[];
  cover_letter: string | null;
  note: string | null;
}

// ---- Offers ----
export type OfferStatus = "pending" | "negotiating" | "accepted" | "declined" | "expired";
export type WorkMode = "onsite" | "hybrid" | "remote";

export interface OfferInput {
  base_salary: number;
  bonus: number;
  /** Total grant value, vesting over `equity_vest_years`. */
  equity: number;
  equity_vest_years: number;
  sign_on: number;
  pto_days: number | null;
  benefits_notes: string | null;
  location: string | null;
  work_mode: WorkMode | null;
  /** "YYYY-MM-DD" */
  start_date: string | null;
  /** "YYYY-MM-DD" */
  deadline: string | null;
  status: OfferStatus;
}

export interface Offer extends OfferInput {
  id: number;
  application_id: number;
  /** base + bonus + one year of equity + sign-on, computed by the backend. */
  first_year_total: number;
  created_at: string;
  updated_at: string;
}

export interface OfferWithApplication extends Offer {
  company: string;
  title: string;
}

export interface AutoBackupItem {
  name: string;
  size_bytes: number;
  created_at: string;
}

export interface AutoBackupStatus {
  enabled: boolean;
  folder: string;
  interval_hours: number;
  keep: number;
  last_backup_at: string | null;
  last_error: string | null;
  backups: AutoBackupItem[];
}

export type AutoBackupUpdate = Partial<
  Pick<AutoBackupStatus, "enabled" | "folder" | "interval_hours" | "keep">
>;
