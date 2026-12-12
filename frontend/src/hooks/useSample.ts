import { useCallback } from 'react'
import { api } from '../api'
import type { SampleGasHousehold, SampleHousehold } from '../types'

export function useSample() {
  const load = useCallback((): Promise<SampleHousehold> => api.sample(), [])
  const loadGas = useCallback((): Promise<SampleGasHousehold> => api.sampleGas(), [])
  return { load, loadGas }
}
