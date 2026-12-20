/** Small accessible UI primitives. */
import {
  useId,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type Ref,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";

function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger" | "link";
  loading?: boolean;
};

export function Button({
  variant = "primary",
  loading = false,
  className,
  children,
  disabled,
  type = "button",
  ...rest
}: ButtonProps) {
  const styles = {
    primary: "bg-green-700 text-white hover:bg-green-800 disabled:bg-green-700/60",
    secondary:
      "bg-white text-slate-900 ring-1 ring-slate-300 ring-inset hover:bg-slate-50 disabled:opacity-60",
    danger: "bg-red-700 text-white hover:bg-red-800 disabled:bg-red-700/60",
    link: "text-green-800 underline underline-offset-2 hover:text-green-900 px-0 py-0",
  }[variant];
  return (
    <button
      type={type}
      className={cx(
        "inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 py-2 font-semibold",
        "focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-green-600",
        "disabled:cursor-not-allowed",
        variant === "link" && "min-h-0",
        styles,
        className,
      )}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading && <Spinner small />}
      {children}
    </button>
  );
}

type FieldProps = InputHTMLAttributes<HTMLInputElement> & {
  label: string;
  error?: string;
  hint?: ReactNode;
  ref?: Ref<HTMLInputElement>;
};

export function TextField({ label, error, hint, id, className, ref, ...rest }: FieldProps) {
  const autoId = useId();
  const inputId = id ?? autoId;
  const hintId = hint ? `${inputId}-hint` : undefined;
  const errorId = error ? `${inputId}-error` : undefined;
  return (
    <div className={cx("flex flex-col gap-1", className)}>
      <label htmlFor={inputId} className="font-medium text-slate-900">
        {label}
        {rest.required && (
          <span aria-hidden="true" className="text-red-700">
            {" "}
            *
          </span>
        )}
      </label>
      {hint && (
        <p id={hintId} className="text-sm text-slate-600">
          {hint}
        </p>
      )}
      <input
        id={inputId}
        ref={ref}
        aria-invalid={error ? true : undefined}
        aria-describedby={[hintId, errorId].filter(Boolean).join(" ") || undefined}
        className={cx(
          "min-h-11 rounded-lg border bg-white px-3 py-2 text-base text-slate-900",
          "focus-visible:outline-3 focus-visible:outline-offset-1 focus-visible:outline-green-600",
          error ? "border-red-700" : "border-slate-400",
        )}
        {...rest}
      />
      {error && (
        <p id={errorId} className="text-sm font-medium text-red-700">
          {error}
        </p>
      )}
    </div>
  );
}

export function Alert({
  tone = "error",
  title,
  children,
  id,
}: {
  tone?: "error" | "success" | "info" | "warning";
  title?: string;
  children?: ReactNode;
  id?: string;
}) {
  const styles = {
    error: "border-red-300 bg-red-50 text-red-900",
    success: "border-green-300 bg-green-50 text-green-900",
    info: "border-sky-300 bg-sky-50 text-sky-900",
    warning: "border-amber-300 bg-amber-50 text-amber-950",
  }[tone];
  return (
    <div
      id={id}
      role={tone === "error" ? "alert" : "status"}
      tabIndex={-1}
      className={cx("rounded-lg border p-4", styles)}
    >
      {title && <p className="font-semibold">{title}</p>}
      {children && <div className={title ? "mt-1" : undefined}>{children}</div>}
    </div>
  );
}

export function Spinner({ small = false, label }: { small?: boolean; label?: string }) {
  return (
    <span className="inline-flex items-center gap-2" role={label ? "status" : undefined}>
      <span
        aria-hidden="true"
        className={cx(
          "inline-block animate-spin rounded-full border-2 border-current border-r-transparent",
          small ? "size-4" : "size-6",
        )}
      />
      {label && <span>{label}</span>}
    </span>
  );
}

export function PageLoading() {
  return (
    <div className="flex justify-center py-16 text-green-800">
      <Spinner label="Loading…" />
    </div>
  );
}

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <section
      className={cx("rounded-2xl bg-white p-5 shadow-sm ring-1 ring-slate-200 sm:p-6", className)}
    >
      {children}
    </section>
  );
}

export function PageTitle({ children, lead }: { children: ReactNode; lead?: ReactNode }) {
  return (
    <header className="mb-6">
      <h1 className="text-2xl font-bold text-slate-900 sm:text-3xl">{children}</h1>
      {lead && <p className="mt-2 text-slate-700">{lead}</p>}
    </header>
  );
}

function useFieldIds(id: string | undefined, hint: ReactNode, error: string | undefined) {
  const autoId = useId();
  const inputId = id ?? autoId;
  const hintId = hint ? `${inputId}-hint` : undefined;
  const errorId = error ? `${inputId}-error` : undefined;
  return {
    inputId,
    hintId,
    errorId,
    describedBy: [hintId, errorId].filter(Boolean).join(" ") || undefined,
  };
}

function FieldFrame({
  label,
  required,
  inputId,
  hint,
  hintId,
  error,
  errorId,
  className,
  children,
}: {
  label: string;
  required?: boolean;
  inputId: string;
  hint?: ReactNode;
  hintId?: string;
  error?: string;
  errorId?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={cx("flex flex-col gap-1", className)}>
      <label htmlFor={inputId} className="font-medium text-slate-900">
        {label}
        {required && (
          <span aria-hidden="true" className="text-red-700">
            {" "}
            *
          </span>
        )}
      </label>
      {hint && (
        <p id={hintId} className="text-sm text-slate-600">
          {hint}
        </p>
      )}
      {children}
      {error && (
        <p id={errorId} className="text-sm font-medium text-red-700">
          {error}
        </p>
      )}
    </div>
  );
}

const controlClass = (error?: string) =>
  cx(
    "min-h-11 rounded-lg border bg-white px-3 py-2 text-base text-slate-900",
    "focus-visible:outline-3 focus-visible:outline-offset-1 focus-visible:outline-green-600",
    error ? "border-red-700" : "border-slate-400",
  );

type SelectProps = SelectHTMLAttributes<HTMLSelectElement> & {
  label: string;
  error?: string;
  hint?: ReactNode;
  ref?: Ref<HTMLSelectElement>;
};

export function SelectField({
  label,
  error,
  hint,
  id,
  className,
  ref,
  children,
  ...rest
}: SelectProps) {
  const ids = useFieldIds(id, hint, error);
  return (
    <FieldFrame
      label={label}
      required={rest.required}
      hint={hint}
      error={error}
      className={className}
      {...ids}
    >
      <select
        id={ids.inputId}
        ref={ref}
        aria-invalid={error ? true : undefined}
        aria-describedby={ids.describedBy}
        className={controlClass(error)}
        {...rest}
      >
        {children}
      </select>
    </FieldFrame>
  );
}

type TextAreaProps = TextareaHTMLAttributes<HTMLTextAreaElement> & {
  label: string;
  error?: string;
  hint?: ReactNode;
  ref?: Ref<HTMLTextAreaElement>;
};

export function TextAreaField({ label, error, hint, id, className, ref, ...rest }: TextAreaProps) {
  const ids = useFieldIds(id, hint, error);
  return (
    <FieldFrame
      label={label}
      required={rest.required}
      hint={hint}
      error={error}
      className={className}
      {...ids}
    >
      <textarea
        id={ids.inputId}
        ref={ref}
        aria-invalid={error ? true : undefined}
        aria-describedby={ids.describedBy}
        className={controlClass(error)}
        rows={4}
        {...rest}
      />
    </FieldFrame>
  );
}

type CheckboxProps = InputHTMLAttributes<HTMLInputElement> & {
  label: ReactNode;
  ref?: Ref<HTMLInputElement>;
};

/** Checkbox with a large (≥44px) clickable label. */
export function Checkbox({ label, className, ref, ...rest }: CheckboxProps) {
  return (
    <label
      className={cx(
        "flex min-h-11 cursor-pointer items-center gap-2 rounded-lg px-3 ring-1 ring-slate-300",
        className,
      )}
    >
      <input type="checkbox" ref={ref} className="size-5 accent-green-700" {...rest} />
      {label}
    </label>
  );
}

export function Badge({ children, tone }: { children: ReactNode; tone: string }) {
  return (
    <span className={cx("inline-block rounded px-2 py-0.5 text-sm font-medium", tone)}>
      {children}
    </span>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-white p-6 text-center">
      <p className="font-semibold text-slate-900">{title}</p>
      {children && <div className="mt-1 text-slate-700">{children}</div>}
    </div>
  );
}
