import { useEffect, useRef, useState } from "react";
import { apiUrl } from "../api.js";
import { useCatalog } from "../catalog/CatalogProvider.jsx";
import { useI18n } from "../i18n/I18nProvider.jsx";

const MIN_AGE_MS = 2000;

function validEmail(value) {
  const text = value.trim();
  if (!text || text.length > 254 || /[\s\r\n]/.test(text) || text.includes("..")) return false;
  return /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(text);
}

function validPhone(value) {
  const text = value.trim();
  if (!text || text.length > 32) return false;
  const plus = (text.match(/\+/g) || []).length;
  if (plus > 1 || (plus === 1 && !text.startsWith("+"))) return false;
  if ((text.match(/\(/g) || []).length !== (text.match(/\)/g) || []).length) return false;
  if (!/^[+\d(][\d\s().-]{6,31}$/.test(text)) return false;
  const digits = text.replace(/\D/g, "");
  if (digits.length < 8 || digits.length > 15) return false;
  return new Set(digits).size > 1;
}

async function solveProof(nonce, difficulty) {
  const full = Math.floor(difficulty / 8);
  const rem = difficulty % 8;
  const encoder = new TextEncoder();
  for (let counter = 0; counter < 5_000_000; counter += 1) {
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", encoder.encode(`${nonce}:${counter}`)));
    let ok = true;
    for (let index = 0; index < full; index += 1) {
      if (digest[index] !== 0) {
        ok = false;
        break;
      }
    }
    if (ok && rem && digest[full] >> (8 - rem)) ok = false;
    if (ok) return counter;
    if (counter % 300 === 299) {
      await new Promise((resolve) => setTimeout(resolve, 0));
    }
  }
  throw new Error("proof");
}

async function fetchChallenge() {
  const response = await fetch(apiUrl("/api/inquiry/challenge"), { method: "POST" });
  const payload = await response.json().catch(() => null);
  if (!response.ok || !payload?.token) throw new Error("challenge");
  return { ...payload, fetchedAt: Date.now() };
}

export default function InquiryForm({ onClose }) {
  const { t } = useI18n();
  const { categories } = useCatalog();
  const questionRef = useRef(null);
  const [category, setCategory] = useState("");
  const [question, setQuestion] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [companyUrl, setCompanyUrl] = useState("");
  const [errors, setErrors] = useState({});
  const [status, setStatus] = useState("");
  const [sending, setSending] = useState(false);
  const challengeRef = useRef(null);
  const liveRef = useRef(true);
  const statusRef = useRef(null);

  useEffect(() => {
    liveRef.current = true;
    fetchChallenge()
      .then((challenge) => {
        if (liveRef.current) challengeRef.current = challenge;
      })
      .catch(() => {
        challengeRef.current = null;
      });
    return () => {
      liveRef.current = false;
    };
  }, []);

  function validate(next = { question, email, phone }) {
    const found = {};
    if (!next.question.trim()) found.question = "inquiry.invalidQuestion";
    if (!validEmail(next.email)) found.email = "inquiry.invalidEmail";
    if (!validPhone(next.phone)) found.phone = "inquiry.invalidPhone";
    return found;
  }

  async function onSubmit(event) {
    event.preventDefault();
    if (sending) return;
    const found = validate();
    setErrors(found);
    setStatus("");
    if (Object.keys(found).length) {
      const field = found.question ? "question" : found.email ? "email" : "phone";
      document.getElementById(`inquiry-${field}`)?.focus();
      return;
    }

    setSending(true);
    try {
      let challenge = challengeRef.current;
      if (!challenge || challenge.exp * 1000 < Date.now() + 30_000) {
        challenge = await fetchChallenge();
        challengeRef.current = challenge;
      }
      const wait = challenge.fetchedAt + MIN_AGE_MS - Date.now();
      if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
      const counter = await solveProof(challenge.nonce, challenge.difficulty);
      const response = await fetch(apiUrl("/api/inquiry"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          category,
          question: question.trim(),
          email: email.trim(),
          phone: phone.trim(),
          company_url: companyUrl,
          nonce: challenge.nonce,
          iat: challenge.iat,
          exp: challenge.exp,
          difficulty: challenge.difficulty,
          token: challenge.token,
          counter,
        }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok || !payload?.ok) throw new Error("send");
      if (!liveRef.current) return;
      setCategory("");
      setQuestion("");
      setEmail("");
      setPhone("");
      setCompanyUrl("");
      setErrors({});
      setStatus("success");
      challengeRef.current = null;
      fetchChallenge()
        .then((next) => {
          if (liveRef.current) challengeRef.current = next;
        })
        .catch(() => {
          challengeRef.current = null;
        });
    } catch {
      if (liveRef.current) setStatus("error");
    } finally {
      if (liveRef.current) setSending(false);
    }
  }

  useEffect(() => {
    if (status) statusRef.current?.focus();
  }, [status]);

  useEffect(() => {
    if (!onClose) return undefined;
    questionRef.current?.focus();
    function onKey(event) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <section className={`inquiry${onClose ? " is-dock" : ""}`} id="inquiry" aria-labelledby="inquiry-title">
      <div className="inquiry-panel">
        <header className="inquiry-header">
          <h2 id="inquiry-title">{t("inquiry.title")}</h2>
          {onClose ? (
            <button type="button" className="inquiry-close" onClick={onClose}>
              {t("inquiry.close")}
            </button>
          ) : null}
        </header>
        <p className="inquiry-lead">{t("inquiry.subtitle")}</p>
        <form className="inquiry-form" onSubmit={onSubmit} noValidate>
          <label className="inquiry-field" htmlFor="inquiry-category">
            <span>{t("inquiry.category")}</span>
            <select
              id="inquiry-category"
              name="category"
              value={category}
              onChange={(event) => setCategory(event.target.value)}
            >
              <option value="">{t("inquiry.categoryDefault")}</option>
              {categories.map((item) => (
                <option key={item.id} value={item.id}>
                  {t(item.titleKey)}
                </option>
              ))}
            </select>
          </label>

          <label className="inquiry-field" htmlFor="inquiry-question">
            <span>{t("inquiry.question")}</span>
            <textarea
              ref={questionRef}
              id="inquiry-question"
              name="question"
              rows={4}
              required
              value={question}
              aria-invalid={errors.question ? "true" : undefined}
              aria-describedby={errors.question ? "inquiry-question-error" : undefined}
              onChange={(event) => setQuestion(event.target.value)}
            />
            {errors.question ? (
              <small id="inquiry-question-error">{t(errors.question)}</small>
            ) : null}
          </label>

          <div className="inquiry-grid">
            <label className="inquiry-field" htmlFor="inquiry-email">
              <span>{t("inquiry.email")}</span>
              <input
                id="inquiry-email"
                name="email"
                type="email"
                autoComplete="email"
                inputMode="email"
                required
                value={email}
                aria-invalid={errors.email ? "true" : undefined}
                aria-describedby={errors.email ? "inquiry-email-error" : undefined}
                onChange={(event) => setEmail(event.target.value)}
              />
              {errors.email ? <small id="inquiry-email-error">{t(errors.email)}</small> : null}
            </label>

            <label className="inquiry-field" htmlFor="inquiry-phone">
              <span>{t("inquiry.phone")}</span>
              <input
                id="inquiry-phone"
                name="tel"
                type="tel"
                autoComplete="tel"
                inputMode="tel"
                required
                value={phone}
                aria-invalid={errors.phone ? "true" : undefined}
                aria-describedby={errors.phone ? "inquiry-phone-error" : undefined}
                onChange={(event) => setPhone(event.target.value)}
              />
              {errors.phone ? <small id="inquiry-phone-error">{t(errors.phone)}</small> : null}
            </label>
          </div>

          <div className="inquiry-hp" aria-hidden="true">
            <label htmlFor="inquiry-company-url">
              Company website
              <input
                id="inquiry-company-url"
                name="company_url"
                type="text"
                tabIndex={-1}
                autoComplete="off"
                value={companyUrl}
                onChange={(event) => setCompanyUrl(event.target.value)}
              />
            </label>
          </div>

          <button className="inquiry-submit" type="submit" disabled={sending} aria-busy={sending}>
            {t("inquiry.submit")}
          </button>
          {sending ? (
            <p className="inquiry-status" role="status">
              {t("inquiry.sending")}
            </p>
          ) : null}

          {status ? (
            <p
              ref={statusRef}
              tabIndex={-1}
              className={`inquiry-status${status === "error" ? " is-error" : " is-success"}`}
              role={status === "error" ? "alert" : "status"}
            >
              {t(status === "error" ? "inquiry.failure" : "inquiry.success")}
            </p>
          ) : null}
        </form>
      </div>
    </section>
  );
}
