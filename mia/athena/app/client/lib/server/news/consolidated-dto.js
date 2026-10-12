export function consolidatedNewsResponseDto(data) {
  // The existing endpoint returns Athena's consolidated-news payload without reshaping it.
  return data;
}

export function consolidatedNewsUnavailableDto() {
  return [];
}
