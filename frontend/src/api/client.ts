import type {
  Analytics,
  AnalyticsRange,
  AppSettings,
  AppSettingsUpdate,
  AutoBackupStatus,
  AutoBackupUpdate,
  Application,
  ApplicationContact,
  ApplicationDetail,
  ApplicationStatus,
  BulkEditPayload,
  ContactDetail,
  ContactInput,
  ContactPage,
  ContactSuggestion,
  Digest,
  DismissedDuplicate,
  DuplicateGroup,
  EmailAccount,
  FollowUpDraft,
  FollowUpReminder,
  HealthStatus,
  Interview,
  InterviewInput,
  LLMProvider,
  Offer,
  OfferInput,
  OfferWithApplication,
  ResumeTailoring,
  ParsedJob,
  SavedView,
  SavedViewConfig,
  ResearchProposal,
  Suggestion,
  SuggestionApprovePayload,
  SyncProgress,
  SyncStarted,
  Tag,
  TagWithCount,
  UpcomingInterview,
  UpdateStatus,
} from "./types";

const BASE = "/api";

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail || detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<HealthStatus>("/health"),

  // Applications
  listApplications: (params?: {
    status?: string;
    search?: string;
    tagIds?: number[];
  }) => {
    const q = new URLSearchParams();
    if (params?.status) q.set("status", params.status);
    if (params?.search) q.set("search", params.search);
    for (const id of params?.tagIds ?? []) q.append("tag_id", String(id));
    const qs = q.toString();
    return request<Application[]>(`/applications${qs ? `?${qs}` : ""}`);
  },
  getApplication: (id: number) =>
    request<ApplicationDetail>(`/applications/${id}`),
  createApplication: (data: Partial<Application>) =>
    request<Application>("/applications", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  updateApplication: (id: number, data: Record<string, unknown>) =>
    request<ApplicationDetail>(`/applications/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  updateStatus: (id: number, status: ApplicationStatus, note?: string) =>
    request<ApplicationDetail>(`/applications/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ status, status_note: note }),
    }),
  deleteApplication: (id: number) =>
    request<{ message: string }>(`/applications/${id}`, { method: "DELETE" }),
  mergeApplications: (sourceId: number, targetId: number) =>
    request<ApplicationDetail>("/applications/merge", {
      method: "POST",
      body: JSON.stringify({ source_id: sourceId, target_id: targetId }),
    }),
  bulkEdit: (payload: BulkEditPayload) =>
    request<{ affected: number; message: string }>("/applications/bulk", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Tags
  listTags: () => request<TagWithCount[]>("/tags"),
  createTag: (name: string, color?: string | null) =>
    request<Tag>("/tags", {
      method: "POST",
      body: JSON.stringify({ name, color: color ?? null }),
    }),
  updateTag: (id: number, data: { name?: string; color?: string | null }) =>
    request<Tag>(`/tags/${id}`, { method: "PATCH", body: JSON.stringify(data) }),
  deleteTag: (id: number) =>
    request<{ message: string }>(`/tags/${id}`, { method: "DELETE" }),
  setApplicationTags: (appId: number, tagIds: number[]) =>
    request<Tag[]>(`/applications/${appId}/tags`, {
      method: "PUT",
      body: JSON.stringify({ tag_ids: tagIds }),
    }),

  // Saved views
  listViews: () => request<SavedView[]>("/views"),
  createView: (name: string, config: SavedViewConfig) =>
    request<SavedView>("/views", {
      method: "POST",
      body: JSON.stringify({ name, config }),
    }),
  updateView: (id: number, data: { name?: string; config?: SavedViewConfig }) =>
    request<SavedView>(`/views/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  deleteView: (id: number) =>
    request<{ message: string }>(`/views/${id}`, { method: "DELETE" }),

  researchApplication: (id: number, url?: string, overwrite = false) =>
    request<ResearchProposal>(`/applications/${id}/research`, {
      method: "POST",
      body: JSON.stringify({ url: url || null, overwrite }),
    }),
  applyResearch: (
    id: number,
    fields: Record<string, string>,
    overwrite: boolean,
    sourceUrl: string
  ) =>
    request<ApplicationDetail>(`/applications/${id}/research/apply`, {
      method: "POST",
      body: JSON.stringify({ fields, overwrite, source_url: sourceUrl }),
    }),
  generateFollowUpDraft: (id: number, contactId?: number | null) =>
    request<FollowUpDraft>(`/applications/${id}/follow-up-draft`, {
      method: "POST",
      body: JSON.stringify({ contact_id: contactId ?? null }),
    }),
  tailorResume: (id: number) =>
    request<ResumeTailoring>(`/applications/${id}/resume-tailoring`, { method: "POST" }),
  listReminders: () => request<FollowUpReminder[]>("/applications/reminders"),
  dismissFollowUp: (id: number) =>
    request<{ message: string }>(`/applications/${id}/dismiss-follow-up`, {
      method: "POST",
    }),
  exportUrl: (format: "csv" | "json") =>
    `${BASE}/applications/export?format=${format}`,
  importApplications: async (file: File) => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${BASE}/applications/import`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        detail = (await res.json()).detail || detail;
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    return res.json() as Promise<{ message: string }>;
  },

  listDuplicates: () => request<DuplicateGroup[]>("/applications/duplicates"),
  listDismissedDuplicates: () =>
    request<DismissedDuplicate[]>("/applications/duplicates/dismissed"),
  dismissDuplicate: (firstId: number, secondId: number) =>
    request<DismissedDuplicate>("/applications/duplicates/dismiss", {
      method: "POST",
      body: JSON.stringify({ first_id: firstId, second_id: secondId }),
    }),
  restoreDuplicate: (firstId: number, secondId: number) =>
    request<{ message: string }>(
      `/applications/duplicates/dismissed/${firstId}/${secondId}`,
      { method: "DELETE" }
    ),

  // Analytics
  getAnalytics: (range: AnalyticsRange = "all") =>
    request<Analytics>(range === "all" ? "/analytics" : `/analytics?range=${range}`),
  getDigest: () => request<Digest>("/digest"),

  // Parse
  parseJob: (text: string) =>
    request<ParsedJob>("/parse", {
      method: "POST",
      body: JSON.stringify({ text }),
    }),

  // Suggestions
  listSuggestions: (status = "pending") =>
    request<Suggestion[]>(`/suggestions?status=${status}`),
  approveSuggestion: (id: number, data?: SuggestionApprovePayload) =>
    request<{ message: string }>(`/suggestions/${id}/approve`, {
      method: "POST",
      body: JSON.stringify(data ?? {}),
    }),
  rejectSuggestion: (id: number) =>
    request<{ message: string }>(`/suggestions/${id}/reject`, {
      method: "POST",
    }),
  bulkApproveSuggestions: (ids: number[]) =>
    request<{ message: string }>("/suggestions/bulk-approve", {
      method: "POST",
      body: JSON.stringify({ ids }),
    }),
  bulkRejectSuggestions: (ids: number[]) =>
    request<{ message: string }>("/suggestions/bulk-reject", {
      method: "POST",
      body: JSON.stringify({ ids }),
    }),

  // Settings + LLM providers
  getSettings: () => request<AppSettings>("/settings"),
  updateSettings: (data: AppSettingsUpdate) =>
    request<AppSettings>("/settings", {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  listProviders: () => request<LLMProvider[]>("/settings/llm-providers"),
  createProvider: (data: Record<string, unknown>) =>
    request<LLMProvider>("/settings/llm-providers", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  testProvider: (data: {
    provider: string;
    model: string;
    api_key?: string | null;
    api_base?: string | null;
  }) =>
    request<{ ok: boolean; message: string }>("/settings/llm-providers/test", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  testSavedProvider: (id: number) =>
    request<{ ok: boolean; message: string }>(
      `/settings/llm-providers/${id}/test`,
      { method: "POST" }
    ),
  updateProvider: (id: number, data: Record<string, unknown>) =>
    request<LLMProvider>(`/settings/llm-providers/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  activateProvider: (id: number) =>
    request<LLMProvider>(`/settings/llm-providers/${id}/activate`, {
      method: "POST",
    }),
  deleteProvider: (id: number) =>
    request<{ message: string }>(`/settings/llm-providers/${id}`, {
      method: "DELETE",
    }),

  // Email accounts
  listEmailAccounts: () => request<EmailAccount[]>("/email-accounts"),
  createEmailAccount: (data: Record<string, unknown>) =>
    request<EmailAccount>("/email-accounts", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  updateEmailAccount: (id: number, data: Record<string, unknown>) =>
    request<EmailAccount>(`/email-accounts/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  deleteEmailAccount: (id: number) =>
    request<{ message: string }>(`/email-accounts/${id}`, { method: "DELETE" }),
  testSavedEmailAccount: (id: number) =>
    request<{ ok: boolean; message: string }>(`/email-accounts/${id}/test`, {
      method: "POST",
    }),
  // Consent page URL; the provider then redirects to the backend's callback.
  startEmailOAuth: (id: number) =>
    request<{ auth_url: string }>(`/email-accounts/${id}/oauth/start`, {
      method: "POST",
    }),
  testEmailConnection: (data: Record<string, unknown>) =>
    request<{ ok: boolean; message: string }>("/email-accounts/test", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  // With sync, the re-analysis starts in the background under the same lock.
  resetEmailAccount: (id: number, sync = false) =>
    request<{ message: string }>(`/email-accounts/${id}/reset${sync ? "?sync=true" : ""}`, {
      method: "POST",
    }),
  // Syncs run in the background (409 if one is already running);
  // follow getSyncProgress for the outcome.
  catchUpEmailAccount: (id: number, lookback = 75) =>
    request<SyncStarted>(`/email-accounts/${id}/catch-up?lookback=${lookback}`, {
      method: "POST",
    }),
  syncEmailAccount: (id: number) =>
    request<SyncStarted>(`/email-accounts/${id}/sync`, { method: "POST" }),
  syncAllEmailAccounts: () =>
    request<SyncStarted>("/email-accounts/sync-all", { method: "POST" }),
  getSyncProgress: () =>
    request<SyncProgress>("/email-accounts/sync-progress"),

  // Contacts
  listContacts: (params?: { search?: string; limit?: number; offset?: number }) => {
    const q = new URLSearchParams();
    if (params?.search) q.set("search", params.search);
    if (params?.limit) q.set("limit", String(params.limit));
    if (params?.offset) q.set("offset", String(params.offset));
    const qs = q.toString();
    return request<ContactPage>(`/contacts${qs ? `?${qs}` : ""}`);
  },
  getContact: (id: number) => request<ContactDetail>(`/contacts/${id}`),
  createContact: (data: ContactInput) =>
    request<ContactDetail>("/contacts", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  updateContact: (id: number, data: ContactInput) =>
    request<ContactDetail>(`/contacts/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  deleteContact: (id: number) =>
    request<{ message: string }>(`/contacts/${id}`, { method: "DELETE" }),
  linkContact: (contactId: number, applicationId: number, relationship: string) =>
    request<ContactDetail>(`/contacts/${contactId}/applications`, {
      method: "POST",
      body: JSON.stringify({ application_id: applicationId, relationship }),
    }),
  unlinkContact: (contactId: number, applicationId: number) =>
    request<ContactDetail>(`/contacts/${contactId}/applications/${applicationId}`, {
      method: "DELETE",
    }),
  listApplicationContacts: (applicationId: number) =>
    request<ApplicationContact[]>(`/applications/${applicationId}/contacts`),
  previewContactSuggestions: () =>
    request<ContactSuggestion[]>("/contacts/suggestions"),
  confirmContactSuggestions: (items: ContactSuggestion[]) =>
    request<{ created: number; linked: number }>("/contacts/suggestions/confirm", {
      method: "POST",
      body: JSON.stringify({ items }),
    }),

  // Interviews
  listApplicationInterviews: (applicationId: number) =>
    request<Interview[]>(`/applications/${applicationId}/interviews`),
  listUpcomingInterviews: (limit = 5) =>
    request<UpcomingInterview[]>(`/interviews?upcoming=true&limit=${limit}`),
  createInterview: (applicationId: number, data: InterviewInput) =>
    request<Interview>(`/applications/${applicationId}/interviews`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  updateInterview: (id: number, data: Partial<InterviewInput>) =>
    request<Interview>(`/interviews/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  deleteInterview: (id: number) =>
    request<{ message: string }>(`/interviews/${id}`, { method: "DELETE" }),
  // The only way an email's proposed time becomes an interview.
  confirmInterviewSuggestion: (
    suggestionId: number,
    data: InterviewInput & { application_id?: number | null }
  ) =>
    request<Interview>(`/suggestions/${suggestionId}/confirm-interview`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  interviewIcsUrl: (id: number) => `${BASE}/interviews/${id}/ics`,
  interviewCalendarUrl: () => `${BASE}/interviews/calendar.ics`,

  // Offers
  listOffers: () => request<OfferWithApplication[]>("/offers"),
  listApplicationOffers: (applicationId: number) =>
    request<Offer[]>(`/applications/${applicationId}/offers`),
  createOffer: (applicationId: number, data: OfferInput) =>
    request<Offer>(`/applications/${applicationId}/offers`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  updateOffer: (id: number, data: Partial<OfferInput>) =>
    request<Offer>(`/offers/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  deleteOffer: (id: number) =>
    request<{ message: string }>(`/offers/${id}`, { method: "DELETE" }),

  // Backup
  backupUrl: () => `${BASE}/backup`,
  restoreBackup: async (file: File) => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${BASE}/backup/restore`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        detail = (await res.json()).detail || detail;
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    return res.json() as Promise<{ message: string }>;
  },

  autoBackupStatus: () => request<AutoBackupStatus>("/backup/auto"),
  updateAutoBackup: (data: AutoBackupUpdate) =>
    request<AutoBackupStatus>("/backup/auto", {
      method: "PUT",
      body: JSON.stringify(data),
    }),
  runAutoBackup: () =>
    request<AutoBackupStatus>("/backup/auto/run", { method: "POST" }),
  restoreAutoBackup: (name: string) =>
    request<{ message: string }>("/backup/auto/restore", {
      method: "POST",
      body: JSON.stringify({ name }),
    }),

  // Updates
  getUpdateStatus: () => request<UpdateStatus>("/updates"),
  checkForUpdate: () =>
    request<UpdateStatus>("/updates/check", { method: "POST" }),
  downloadUpdate: () =>
    request<UpdateStatus>("/updates/download", { method: "POST" }),
  installUpdate: () =>
    request<{ ok: boolean; version: string; message: string }>(
      "/updates/install",
      { method: "POST" }
    ),
};
