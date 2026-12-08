import DOMPurify from "dompurify";

/**
 * Sanitize untrusted HTML/Markdown fragments before rendering so scripts,
 * unsafe URLs, and inline event handlers are stripped cleanly.
 */
export function sanitizeHtml(dirty: string): string {
  return DOMPurify.sanitize(dirty, {
    ALLOWED_TAGS: ["b", "i", "em", "strong", "code", "pre", "p", "ul", "ol", "li", "br"],
    ALLOWED_ATTR: [],
  });
}
