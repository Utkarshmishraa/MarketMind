export function newsResponseDto(payload) {
  // Preserve the established Athena news payload shape.
  return payload;
}

export function newsStaleDto(payload) {
  return { ...payload, stale: true };
}

export function newsUnavailableDto(error) {
  return {
    message: 'News service could not be reached.',
    detail: error instanceof Error ? error.message : 'unknown error',
  };
}
