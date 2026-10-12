export function stockDeepDiveResponseDto(data) {
  // Preserve Athena's established stock deep-dive payload shape.
  return data;
}

export function stockDeepDiveUnavailableDto() {
  return { message: 'AI service unavailable' };
}
