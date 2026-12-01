import { useEffect, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import { isActive, json, requestErrorMessage, vercelEnvironment } from "../../lib/api";
import type { Job } from "../../lib/api";

const POLL_INTERVAL_MS = 400;

export function useJobPolling(
  jobId: string | undefined,
  token: string | null,
  setJob: Dispatch<SetStateAction<Job | null>>,
) {
  const [pollError, setPollError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!jobId || !token) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;

    async function poll() {
      try {
        const advance = vercelEnvironment && vercelEnvironment !== "production";
        const next = await json<Job>(`/v1/jobs/${jobId}${advance ? "/advance" : ""}`, token ?? undefined, {
          method: advance ? "POST" : "GET", signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setJob((current) => {
          if (current?.id !== next.id || !isActive(current.status) || current.finished > next.finished) {
            return current;
          }
          return next;
        });
        if (isActive(next.status)) timer = setTimeout(poll, POLL_INTERVAL_MS);
      } catch (cause) {
        if (!controller.signal.aborted) setPollError(requestErrorMessage(cause));
      }
    }

    timer = setTimeout(poll, POLL_INTERVAL_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [attempt, jobId, setJob, token]);

  function clearPollError() {
    setPollError("");
  }

  function retryPolling() {
    clearPollError();
    setAttempt((value) => value + 1);
  }

  return { pollError, clearPollError, retryPolling };
}
