import type { FieldValues, Path, UseFormSetError } from "react-hook-form";

import { ApiError } from "@/api/client";

/**
 * Map a server error onto the form: field-level 422 messages go to their fields;
 * anything else is returned as a form-level message.
 */
export function applyServerError<T extends FieldValues>(
  err: unknown,
  setError: UseFormSetError<T>,
  fields: readonly Path<T>[],
): string | null {
  if (err instanceof ApiError) {
    const fieldErrors = err.fieldErrors();
    let mapped = false;
    for (const [field, message] of Object.entries(fieldErrors)) {
      if ((fields as readonly string[]).includes(field)) {
        setError(field as Path<T>, { type: "server", message });
        mapped = true;
      }
    }
    if (mapped) return null;
    return err.message;
  }
  return "Something went wrong. Please try again.";
}

export const PASSWORD_HINT = "At least 10 characters. A short phrase is easy to remember.";
