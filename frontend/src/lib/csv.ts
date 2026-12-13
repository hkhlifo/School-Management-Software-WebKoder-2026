/**
 * RFC-4180 CSV cell sanitizer and formula-injection shield.
 * Neutralizes characters that trigger formula execution in spreadsheet applications
 * (=, +, -, @, \t, \r) and properly escapes embedded double quotes.
 */
export function sanitizeCsvCell(value: unknown): string {
  if (value === null || value === undefined) {
    return '""';
  }
  let str = String(value);

  // If starts with dangerous spreadsheet formula triggers, prefix with a single quote
  if (/^[=+\-@\t\r]/.test(str)) {
    str = "'" + str;
  }

  // RFC-4180: escape double quotes by doubling them
  const escaped = str.replace(/"/g, '""');
  return `"${escaped}"`;
}
