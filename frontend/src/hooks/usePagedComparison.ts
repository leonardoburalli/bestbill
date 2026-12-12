import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from '../api'

export const SLOW_AFTER_MS = 4_000

export type ComparisonStatus = 'idle' | 'loading' | 'success' | 'error'

export const toApiError = (e: unknown) =>
  e instanceof ApiError ? e : new ApiError('Errore imprevisto. Riprova.', 0)

/**
 * Generic "one comparison at a time" state machine shared by electricity, gas and dual.
 * `run` replaces the data (page 1); `loadMore` asks for the next page and appends it.
 * Starting any request aborts the one in flight and a response from an aborted request is dropped,
 * so a late page can never land on newer data.
 *
 * - `fetchPage(req, signal)` performs the request (called at call time, so mocks/updates apply).
 * - `count(data)` is the number of rows already loaded (the next offset).
 * - `merge(base, next)` appends a new page to the data on screen.
 * - `withOffset(req, offset)` sets the offset on the request.
 */
export interface PagedConfig<Req, Res> {
  fetchPage: (req: Req, signal: AbortSignal) => Promise<Res>
  count: (data: Res) => number
  merge: (base: Res, next: Res) => Res
  withOffset: (req: Req, offset: number) => Req
}

export function usePagedComparison<Req, Res>(config: PagedConfig<Req, Res>) {
  const [status, setStatus] = useState<ComparisonStatus>('idle')
  const [data, setDataState] = useState<Res | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [slow, setSlow] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [moreError, setMoreError] = useState<ApiError | null>(null)
  const controllerRef = useRef<AbortController | null>(null)
  const slowTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const dataRef = useRef<Res | null>(null)
  const inFlightRef = useRef<'run' | 'more' | null>(null)
  const configRef = useRef(config)
  configRef.current = config

  const setData = useCallback((d: Res | null) => {
    dataRef.current = d
    setDataState(d)
  }, [])

  const cancel = useCallback(() => {
    controllerRef.current?.abort()
    controllerRef.current = null
    inFlightRef.current = null
    if (slowTimerRef.current) clearTimeout(slowTimerRef.current)
    slowTimerRef.current = null
    setLoadingMore(false)
  }, [])

  useEffect(() => cancel, [cancel])

  const run = useCallback(
    (req: Req) => {
      cancel()
      const controller = new AbortController()
      controllerRef.current = controller
      inFlightRef.current = 'run'
      setStatus('loading')
      setError(null)
      setMoreError(null)
      setSlow(false)
      slowTimerRef.current = setTimeout(() => setSlow(true), SLOW_AFTER_MS)
      configRef.current
        .fetchPage(req, controller.signal)
        .then((res) => {
          if (controller.signal.aborted) return
          cancel()
          setData(res)
          setSlow(false)
          setStatus('success')
        })
        .catch((e: unknown) => {
          if (controller.signal.aborted) return
          if (e instanceof DOMException && e.name === 'AbortError') return
          cancel()
          setSlow(false)
          setError(toApiError(e))
          setStatus('error')
        })
    },
    [cancel, setData],
  )

  /** Next page. Ignored while another request is in flight or when there is nothing loaded yet.
   *  The caller passes the same request as the data on screen; the offset is added here. */
  const loadMore = useCallback(
    (req: Req) => {
      const base = dataRef.current
      if (!base || inFlightRef.current) return
      const cfg = configRef.current
      const controller = new AbortController()
      controllerRef.current = controller
      inFlightRef.current = 'more'
      setLoadingMore(true)
      setMoreError(null)
      cfg
        .fetchPage(cfg.withOffset(req, cfg.count(base)), controller.signal)
        .then((res) => {
          if (controller.signal.aborted) return
          cancel()
          setData(cfg.merge(base, res))
        })
        .catch((e: unknown) => {
          if (controller.signal.aborted) return
          if (e instanceof DOMException && e.name === 'AbortError') return
          cancel()
          setMoreError(toApiError(e))
        })
    },
    [cancel, setData],
  )

  const reset = useCallback(() => {
    cancel()
    setStatus('idle')
    setData(null)
    setError(null)
    setMoreError(null)
    setSlow(false)
  }, [cancel, setData])

  return { status, data, error, slow, loadingMore, moreError, run, loadMore, reset }
}
