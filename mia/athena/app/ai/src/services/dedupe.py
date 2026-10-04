from difflib import SequenceMatcher
from typing import List

from src.schemas import DedupeCluster, DedupeRequest, DedupeResponse, Story


def _normalize(text: str) -> str:
    return " ".join((text or "").lower().strip().split())


def _is_similar(a: Story, b: Story, threshold: float) -> bool:
    title_a = _normalize(a.title)
    title_b = _normalize(b.title)
    if not title_a or not title_b:
        return False

    ratio = SequenceMatcher(None, title_a, title_b).ratio()
    if ratio >= threshold:
        return True

    tokens_a = set(title_a.split())
    tokens_b = set(title_b.split())
    if not tokens_a or not tokens_b:
        return False

    overlap = len(tokens_a.intersection(tokens_b)) / max(1, min(len(tokens_a), len(tokens_b)))
    return overlap >= 0.72


def dedupe_stories(payload: DedupeRequest) -> DedupeResponse:
    stories = payload.stories
    clusters: List[DedupeCluster] = []
    assigned = [False] * len(stories)

    for i, anchor in enumerate(stories):
        if assigned[i]:
            continue

        group_indices = [i]
        assigned[i] = True
        for j in range(i + 1, len(stories)):
            if assigned[j]:
                continue
            if _is_similar(anchor, stories[j], payload.title_similarity_threshold):
                assigned[j] = True
                group_indices.append(j)

        group_story_ids = [stories[idx].id for idx in group_indices]
        sources = {stories[idx].source for idx in group_indices if stories[idx].source}
        clusters.append(
            DedupeCluster(
                clusterId=f"c-{anchor.id}",
                representativeId=anchor.id,
                storyIds=group_story_ids,
                sourceCount=len(sources),
            )
        )

    return DedupeResponse(clusters=clusters)
