"""Score-ranking metrics reused by standalone benchmark scripts."""


def auroc(labels: list[int], scores: list[float]) -> float:
    """Rank-based Mann–Whitney AUROC, with equal scores receiving half credit.

    Labels must be 0 or 1, with higher scores indicating the positive class.
    Average ranks make the computation O(n log n). Both classes are required.
    """
    pairs = sorted(zip(scores, labels, strict=True))
    n_pos = sum(labels)
    n_neg = len(labels) - n_pos
    if n_pos == 0 or n_neg == 0:
        raise ValueError("auroc needs both classes present")
    rank_sum = 0.0
    i = 0
    n = len(pairs)
    while i < n:
        j = i
        while j < n and pairs[j][0] == pairs[i][0]:
            j += 1
        avg_rank = (i + 1 + j) / 2.0
        for k in range(i, j):
            if pairs[k][1] == 1:
                rank_sum += avg_rank
        i = j
    return (rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)
