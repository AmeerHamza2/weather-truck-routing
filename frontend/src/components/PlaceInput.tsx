import { useEffect, useId, useRef, useState } from "react";
import { api } from "../api";
import type { Place } from "../types";

interface Props {
  label: string;
  value: Place | string;
  onChange: (v: Place | string) => void;
  placeholder?: string;
  error?: string;
}

/** Text input with debounced, abortable geocoding suggestions and keyboard navigation. */
export function PlaceInput({ label, value, onChange, placeholder, error }: Props) {
  const id = useId();
  const text = typeof value === "string" ? value : value.label;
  const [items, setItems] = useState<Place[]>([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [loading, setLoading] = useState(false);
  const typed = useRef(false);

  useEffect(() => {
    if (!typed.current || typeof value !== "string" || value.trim().length < 3) {
      setItems([]);
      return;
    }
    const ctrl = new AbortController();
    const t = setTimeout(async () => {
      setLoading(true);
      try {
        const res = await api.geocode(value, ctrl.signal);
        setItems(res);
        setOpen(true);
        setActive(-1);
      } catch {
        /* suggestions are best-effort */
      } finally {
        if (!ctrl.signal.aborted) setLoading(false);
      }
    }, 300);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [value]);

  const pick = (p: Place) => {
    typed.current = false;
    onChange(p);
    setOpen(false);
    setItems([]);
  };

  return (
    <div className="field place">
      <label htmlFor={id}>{label}</label>
      <div className="place-wrap">
        <input
          id={id}
          value={text}
          placeholder={placeholder}
          autoComplete="off"
          role="combobox"
          aria-expanded={open && items.length > 0}
          aria-controls={`${id}-list`}
          aria-invalid={!!error}
          onChange={(e) => {
            typed.current = true;
            onChange(e.target.value);
          }}
          onFocus={() => items.length && setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
          onKeyDown={(e) => {
            if (!open || !items.length) return;
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setActive((a) => (a + 1) % items.length);
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setActive((a) => (a <= 0 ? items.length - 1 : a - 1));
            } else if (e.key === "Enter" && active >= 0) {
              e.preventDefault();
              pick(items[active]);
            } else if (e.key === "Escape") {
              setOpen(false);
            }
          }}
        />
        {loading && <span className="spinner sm" aria-hidden />}
        {typeof value !== "string" && <span className="pin-ok" title="Location confirmed">✓</span>}
        {open && items.length > 0 && (
          <ul className="suggestions" id={`${id}-list`} role="listbox">
            {items.map((p, i) => (
              <li
                key={`${p.lat},${p.lng},${i}`}
                role="option"
                aria-selected={i === active}
                className={i === active ? "active" : ""}
                onMouseDown={(e) => {
                  e.preventDefault();
                  pick(p);
                }}
              >
                {p.label}
              </li>
            ))}
          </ul>
        )}
      </div>
      {error && <p className="field-error">{error}</p>}
    </div>
  );
}
