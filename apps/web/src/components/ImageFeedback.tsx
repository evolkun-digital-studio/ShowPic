"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useRef, useState, type RefObject } from "react";
import { Card, Pill, btnPrimary } from "@/components/studio/StudioShell";
import { ApiError, api } from "@/lib/api";
import {
  COMMENT_MAX, FIX_ANSWERS, PROBLEMS, correctionNames, isUnsaved, toggleSignal,
  type Feedback, type FeedbackSignal, type FixAnswer,
} from "@/lib/feedback";

/** Saves text that is still unsaved; false when that failed. The page calls it before regenerating. */
export type SaveDraft = () => Promise<boolean>;

/** Optional rating and written feedback for one finished image. Hidden while self-learning is off; asks the workspace
 *  owner to agree when that is all that is missing. Reported problems are corrected in the next version and in later
 *  shoots. */
export function ImageFeedback({ shootId, outputId, version, saveDraftRef }: {
  shootId: string; outputId: string; version: number; saveDraftRef?: RefObject<SaveDraft | null>;
}) {
  const qc = useQueryClient();
  const key = ["feedback", shootId, outputId, version];
  const feedback = useQuery({
    queryKey: key, queryFn: () => api.feedback(shootId, outputId), retry: 2,
    // the comment is read in the background, usually within seconds
    refetchInterval: (q) => (q.state.data?.status === "pending" ? 2000 : false),
  });
  const [draft, setDraft] = useState<string | null>(null); // null = shows the saved text
  const stored = (data: Feedback) => { qc.setQueryData<Feedback>(key, data); };
  const save = useMutation({
    mutationFn: ({ signals, comment }: { signals: FeedbackSignal[]; comment?: string }) =>
      api.setFeedback(shootId, outputId, signals, version, comment),
    onSuccess: (data, sent) => {
      stored(data);
      // keep what was typed while the request was on its way
      if (sent.comment !== undefined) setDraft((now) => (now === sent.comment ? null : now));
    },
    onError: () => qc.invalidateQueries({ queryKey: key }),
  });
  const remove = useMutation({
    mutationFn: () => api.deleteFeedback(shootId, outputId),
    onSuccess: () => { setDraft(null); save.reset(); restore.reset(); return qc.invalidateQueries({ queryKey: key }); },
  });
  const restore = useMutation({ mutationFn: () => api.restoreFeedback(shootId, outputId), onSuccess: stored });
  const answer = useMutation({
    mutationFn: (a: FixAnswer) => api.answerFix(shootId, outputId, a, version), onSuccess: stored,
  });
  const rating = useMutation({
    mutationFn: (choice: { stars?: number | null; preferred?: boolean }) => api.rateFeedback(shootId, outputId, version, choice),
    onSuccess: data => { stored(data); latest.current = null; setPicked(null); return qc.invalidateQueries({ queryKey: ["feedback", shootId] }); },
  });
  const busy = save.isPending || remove.isPending || restore.isPending || answer.isPending || rating.isPending;

  // The selection while clicks are still being saved. A click made meanwhile builds on it, so none is lost.
  const latest = useRef<FeedbackSignal[] | null>(null);
  const [picked, setPicked] = useState<FeedbackSignal[] | null>(null);
  const chosen = picked ?? feedback.data?.signals ?? [];
  const lastSave = useRef<Promise<boolean>>(Promise.resolve(true));

  /** Saves run one after the other. The result is false when it failed; the message is shown below the text box. */
  function submit(sent: { signals: FeedbackSignal[]; comment?: string }): Promise<boolean> {
    for (const m of [remove, restore, answer]) m.reset(); // an older error or "Saved." no longer applies
    lastSave.current = lastSave.current.then(() => save.mutateAsync(sent)).then(() => true, () => false);
    return lastSave.current;
  }
  async function saveDraft(): Promise<boolean> {
    let data = feedback.data;
    // Not loaded (server error): load first, so saving the text cannot overwrite a rating that is not shown
    if (!data && draft?.trim()) data = (await feedback.refetch()).data;
    if (!data && draft?.trim()) return false;
    if (data?.available && draft !== null && isUnsaved(draft, data.comment)) {
      return submit({ signals: latest.current ?? data.signals, comment: draft });
    }
    return latest.current || save.isPending ? lastSave.current : true; // a click on a button may still be on its way
  }
  useEffect(() => {
    if (!saveDraftRef) return;
    saveDraftRef.current = saveDraft;
    return () => { saveDraftRef.current = null; };
  });

  const asking = !!feedback.data?.needs_consent;
  const me = useQuery({ queryKey: ["me"], queryFn: api.me, enabled: asking });
  const agree = useMutation({
    mutationFn: () => api.setMlConsent(true),
    onSuccess: (data) => {
      qc.setQueryData(["ml-consent"], data);
      return qc.invalidateQueries({ queryKey: ["feedback"] });
    },
  });
  const data: Feedback = feedback.data ?? { available: true, signals: [], comment: null };
  const loaded = !!feedback.data;
  const text = draft ?? data.comment ?? "";
  const unsaved = isUnsaved(draft, data.comment);
  // Never hidden by the rating, a failed request or an older server: what cannot be saved is said below the box
  const box = (
    <div>
      <label htmlFor={`feedback-comment-${outputId}`} className="text-[13px] font-semibold">Write your feedback (optional)</label>
      <textarea
        id={`feedback-comment-${outputId}`}
        rows={3}
        maxLength={COMMENT_MAX}
        value={text}
        onChange={(e) => { setDraft(e.target.value); save.reset(); }}
        aria-describedby={`feedback-count-${outputId}`}
        placeholder="Describe what you would like us to improve..."
        className="mt-2 block w-full resize-y rounded-2xl border border-[#DEDEDA] bg-white px-4 py-3 text-[14px] text-sp-text outline-none placeholder:text-sp-text3 focus:border-[#0A0A0A]"
      />
      <div className="mt-2 flex flex-wrap items-center gap-x-4">
        <button type="button" onClick={() => void saveDraft()} disabled={busy || asking || feedback.isFetching && !loaded || !unsaved}
          className="btn-dark inline-flex min-h-[40px] items-center justify-center rounded-full px-5 text-[13px] font-semibold transition disabled:cursor-not-allowed disabled:opacity-40">
          Save feedback
        </button>
        {data.has_feedback && (
          <button type="button" onClick={() => { if (!busy) remove.mutate(); }}
            className="min-h-[44px] text-[13px] text-sp-text2 underline-offset-4 hover:underline">
            Delete
          </button>
        )}
        {!data.has_feedback && data.restorable && (
          <button type="button" onClick={() => { if (!busy) restore.mutate(); }}
            className="min-h-[44px] text-[13px] text-sp-text2 underline underline-offset-4">
            Restore deleted feedback
          </button>
        )}
        <span id={`feedback-count-${outputId}`} className="ml-auto text-[12px] tabular-nums text-sp-text2">{text.length}/{COMMENT_MAX}</span>
      </div>
    </div>
  );
  if (asking) {
    return (
      <Card className="!p-5 sm:!p-6">
        <div>
          <h2 className="text-[15px] font-bold">Help the AI improve your images</h2>
          <p className="mt-1 text-[13px] text-sp-text2">
            Tell us what is wrong with an image, and the AI is told to correct it in the next version and in later shoots.
          </p>
        </div>
        {me.data?.role === "owner" ? (
          <>
            <p className="text-[13px] text-sp-text2">
              This also allows Drapecam to use your generated images, their settings and your feedback to improve its
              models. Your uploaded photos are never used. You can turn it off any time in{" "}
              <Link href="/settings" className="font-semibold text-sp-text underline underline-offset-4">Settings</Link>.
            </p>
            <button type="button" onClick={() => agree.mutate()} disabled={agree.isPending} className={btnPrimary}>
              {agree.isPending ? "Turning on…" : "Agree and give feedback"}
            </button>
            {agree.isError && <p role="alert" className="text-[13px] text-red-600">Couldn&apos;t turn it on. Please try again.</p>}
          </>
        ) : me.data ? (
          <p className="text-[13px] text-sp-text2">The workspace owner needs to turn this on in Settings first.</p>
        ) : null}
        {box}
      </Card>
    );
  }
  if (!data.available) return null; // the administrator turned feedback off, or there is no finished image
  const click = (s: FeedbackSignal) => {
    if (!loaded || remove.isPending || restore.isPending) return;
    const next = toggleSignal(latest.current ?? data.signals, s);
    latest.current = next;
    setPicked(next);
    void submit({ signals: next }).then(() => {
      if (latest.current === next) { latest.current = null; setPicked(null); } // nothing newer was clicked
    });
  };
  const names = correctionNames(data);
  const failed = save.error ?? remove.error ?? restore.error ?? answer.error ?? rating.error;

  return (
    <Card className="!p-5 sm:!p-6">
      {data.outcome && (
        <div className="border-b border-sp-inset pb-4">
          <h2 id={`fixed-title-${outputId}`} className="text-[15px] font-bold">Did we fix your issue?</h2>
          <p className="mb-3 mt-1 text-[13px] text-sp-text2">You asked us to correct: {data.outcome.issues.join(", ")}.</p>
          <div role="group" aria-labelledby={`fixed-title-${outputId}`} className="flex flex-wrap gap-2">
            {FIX_ANSWERS.map((a) => (
              <Pill key={a.id} active={(answer.isPending ? answer.variables : data.outcome?.answer) === a.id}
                onClick={() => { if (!busy) answer.mutate(a.id); }}>{a.label}</Pill>
            ))}
          </div>
        </div>
      )}
      <div>
        <h2 id={`feedback-title-${outputId}`} className="text-[15px] font-bold">How is this image? (optional)</h2>
        <p className="mt-1 text-[13px] text-sp-text2">
          {data.corrects === false
            ? "Your rating helps us improve later images."
            : "Tell us what is wrong, then regenerate: the AI is told to correct it. Problems you report often are also corrected in later shoots."}
        </p>
      </div>
      <div role="group" aria-labelledby={`feedback-title-${outputId}`} className="flex flex-wrap gap-2">
        <Pill active={chosen.includes("like")} onClick={() => click("like")}>Good</Pill>
        <Pill active={chosen.includes("dislike")} onClick={() => click("dislike")}>Not good</Pill>
      </div>
      {chosen.includes("dislike") && (
        <div role="group" aria-label="What is wrong?" className="flex flex-wrap gap-2">
          {PROBLEMS.map((p) => <Pill key={p.id} active={chosen.includes(p.id)} onClick={() => click(p.id)}>{p.label}</Pill>)}
        </div>
      )}
      {data.rating_available && <div className="space-y-3">
        <div role="group" aria-label="Rate this image out of five" className="flex flex-wrap items-center gap-2">
          <span className="mr-1 text-[13px] text-sp-text2">Rating</span>
          {[1, 2, 3, 4, 5].map(stars => <button key={stars} type="button" aria-label={`Rate ${stars} out of 5`}
            aria-pressed={data.stars === stars} disabled={busy || !loaded}
            className={`min-h-11 min-w-11 rounded-full border text-sm disabled:opacity-40 ${data.stars === stars ? "border-black bg-black text-white" : "border-sp-inset"}`}
            onClick={() => { void saveDraft().then(ok => { if (ok) rating.mutate({ stars }); }); }}>{stars}</button>)}
        </div>
        <button type="button" disabled={busy || !loaded || data.stars != null && data.stars < 3}
          aria-pressed={Boolean(data.preferred)} className="min-h-11 text-[13px] underline disabled:opacity-40"
          onClick={() => { void saveDraft().then(ok => { if (ok) rating.mutate({ preferred: !data.preferred }); }); }}>
          {data.preferred ? "Preferred image · undo" : "Prefer this image"}
        </button>
      </div>}
      {box}
      {failed ? (
        <p role="alert" className="text-[13px] text-red-600">
          {save.isError && save.variables.comment !== undefined && data.comment === undefined
            ? "Your text is not saved yet: the server still has to be updated for written feedback. Your text stays here."
            : failed instanceof ApiError ? failed.message : "Couldn't save. Check your connection and try again."}
        </p>
      ) : feedback.isError ? (
        <p role="alert" className="text-[13px] text-red-600">
          Couldn&apos;t load your saved feedback.{unsaved && " Your text is not saved yet."}{" "}
          <button type="button" onClick={() => void feedback.refetch()} className="underline underline-offset-4">Try again</button>
        </p>
      ) : (
        <p role="status" className="text-[13px] text-sp-text2">
          {save.isPending || restore.isPending || rating.isPending ? "Saving…"
            : remove.isPending ? "Deleting…"
              : unsaved ? "Not saved yet."
                : save.isSuccess || restore.isSuccess || answer.isSuccess || rating.isSuccess ? "Saved."
                  : ""}
        </p>
      )}
      {data.status === "pending" && <p className="text-[13px] text-sp-text2">Reading your feedback…</p>}
      {names && data.status !== "pending" && (
        <p className="text-[13px] text-sp-text2">The next version will correct: <span className="font-semibold text-sp-text">{names}</span>.</p>
      )}
      {!!data.corrections?.not_applied.length && (
        <p className="text-[13px] text-sp-text2">Stays as it is: {data.corrections.not_applied.join(", ")}.</p>
      )}
      {data.status === "ready" && data.comment && data.corrects !== false && !names && !data.corrections?.not_applied.length && (
        <p className="text-[13px] text-sp-text2">We found nothing to correct in your text. Name the part and what is wrong with it.</p>
      )}
    </Card>
  );
}
