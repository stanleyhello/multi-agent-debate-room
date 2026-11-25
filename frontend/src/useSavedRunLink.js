import { useEffect } from 'react';
import { useLocation, useSearchParams } from 'react-router-dom';

export function useSavedRunLink(currentRunId, enabled = true) {
  const [params, setParams] = useSearchParams();
  const { hash } = useLocation();
  const id = params.get('run');
  const linkedRunId = enabled && /^[a-f0-9]{32}$/.test(id ?? '') ? id : null;

  useEffect(() => {
    if (hash === '#saved-run' && linkedRunId && currentRunId === linkedRunId) {
      document.getElementById('saved-run')?.scrollIntoView();
    }
  }, [hash, linkedRunId, currentRunId]);

  function updateRunLink(nextId) {
    if (!linkedRunId || nextId === linkedRunId) return;
    const next = new URLSearchParams(params);
    if (nextId) next.set('run', nextId);
    else next.delete('run');
    setParams(next, { replace: true });
  }

  return { linkedRunId, updateRunLink };
}
