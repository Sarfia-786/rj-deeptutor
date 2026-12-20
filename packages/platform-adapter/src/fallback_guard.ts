export interface Ses2FallbackEnvelope {
  code: string;
  retryable: boolean;
  degraded_fallback_used: boolean;
  correlation_id: string;
  detail: string;
}

export function buildSes2Fallback(
  ownerCode: string,
  correlationId: string,
  detail: string
): Ses2FallbackEnvelope {
  return {
    code: `${ownerCode}_PROVIDER_UNAVAILABLE`,
    retryable: true,
    degraded_fallback_used: true,
    correlation_id: correlationId,
    detail,
  };
}
