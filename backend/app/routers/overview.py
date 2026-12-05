"""The overview of an uploaded dataset: run a query per card, hand the frames to the profiler."""

from typing import Any

from app.routers.common import Queries
from app.schemas import Lens
from app.services import profiler, upload_queries


def build_overview(queries: Queries, dataset_id: str, lens: Lens) -> dict[str, Any]:
    profile = queries.upload
    n_rows = int(queries.run(upload_queries.get_column_counts, profile).iloc[0]["n_rows"])
    cards, summaries, counts, date_span = [], {}, {}, 0
    for column in profile.columns:
        if column.role == "id":
            continue
        if column.role == "numeric":
            values = queries.run(upload_queries.get_numeric_values, profile, column)["value"]
            card = profiler.numeric_card(column.name, values)
            summaries[column.name] = card.summary
        elif column.role == "date":
            daily = queries.run(upload_queries.get_daily_counts, profile, column)
            card = profiler.date_card(column.name, daily)
            if column == profile.date_column and card.min is not None:
                if card.max.year <= profiler.LAST_SERIES_YEAR:  # else no series can run
                    date_span = (card.max - card.min).days + 1
        else:
            # One more than the most a small-values check reads, and enough for the top list.
            limit = profiler.GROUP_VALUES[1] + 1
            counts[column.name] = queries.run(
                upload_queries.get_value_counts, profile, column, limit
            )
            card = profiler.categorical_card(column, counts[column.name], n_rows)
        cards.append(card)
    date = profile.date_column
    response = {
        "dataset_id": dataset_id,
        "table": profile.table,
        "n_rows": n_rows,
        "date_column": None if date is None else date.name,
        "cards": cards,
    }
    if lens == "statistical":
        metrics = profiler.check_metrics(profile)
        pairs = {}
        if metrics:
            for column in profile.groupable:
                pairs[column.name] = queries.run(
                    upload_queries.get_group_values, profile, column, metrics
                )
        inputs = profiler.CheckInputs(dataset_id, profile, summaries, counts, pairs, date_span)
        checks = profiler.overview_checks(inputs)
        # Presets carry only the dataset: leave the unset filters out of the response.
        response["checks"] = [check.model_dump(mode="json", exclude_unset=True) for check in checks]
    return response | {"sql": queries.sql}
