/** A mailto: link for a drafted email. Opens the user's mail client; sends nothing. */
export function mailtoUrl(to: string | null, subject: string, body: string): string {
  const params = `subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
  return `mailto:${to ? encodeURIComponent(to).replace(/%40/g, "@") : ""}?${params}`;
}
