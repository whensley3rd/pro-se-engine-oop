// Case File Index.csv rows, matching the Python csv module's default dialect
// (QUOTE_MINIMAL, "\r\n" line ends) and the original engine's 14 columns.
export const INDEX_FIELDS = [
  "CaseNumber", "County", "Caption", "Category", "EventDate", "EventIndex",
  "Description", "CreatedDateTime", "JudicialOfficer", "FilingParty",
  "DownloadedDateTime", "SourceUrl", "LocalPath", "SHA256",
];

const cell = (value) => {
  const text = String(value ?? "");
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
};

export const csvHeader = () => INDEX_FIELDS.join(",") + "\r\n";
export const csvRow = (row) => INDEX_FIELDS.map((f) => cell(row[f])).join(",") + "\r\n";
