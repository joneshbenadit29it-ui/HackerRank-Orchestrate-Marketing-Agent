
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd


# ============================================================
# PATHS AND DATABASES
# ============================================================

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "dataset"
RESULTS = ROOT / "results"

REQUESTS_FILE = DATASET / "marketing_requests.csv"
OUTPUT_FILE = RESULTS / "evidence_retrieval_sample.json"

DATABASES = {
    "scopes": ("case_scopes.sqlite", "case_scopes"),
    "ads": ("ads.sqlite", "ads"),
    "limits": ("ad_limits.sqlite", "ad_limits"),
    "delivery": ("delivery_report.sqlite", "delivery_report"),
    "outcomes": ("outcome_reports.sqlite", "outcome_reports"),
    "secondary": ("secondary_reports.sqlite", "secondary_reports"),
    "ab_tests": ("ab_tests.sqlite", "ab_tests"),
    "video": ("video_segment_metrics.sqlite", "video_segment_metrics"),
}


# ============================================================
# GENERAL HELPERS
# ============================================================

def safe_value(value: Any) -> Any:
    if value is None:
        return None

    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass

    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, AttributeError):
            pass

    if isinstance(value, (str, int, float, bool)):
        return value

    return str(value)


def dataframe_records(df: pd.DataFrame) -> list[dict]:
    return [
        {str(k): safe_value(v) for k, v in row.items()}
        for row in df.to_dict(orient="records")
    ]


def date_series(df: pd.DataFrame, column: str) -> pd.Series:
    return pd.to_datetime(
        df[column], errors="coerce"
    ).dt.normalize()


def read_database_tables() -> dict[str, pd.DataFrame]:
    tables = {}

    for key, (filename, table_name) in DATABASES.items():
        path = DATASET / filename

        if not path.exists():
            raise FileNotFoundError(
                f"Missing database: {path}"
            )

        with sqlite3.connect(str(path)) as connection:
            tables[key] = pd.read_sql_query(
                f'SELECT * FROM "{table_name}"',
                connection
            )

    return tables


def load_requests() -> pd.DataFrame:
    if not REQUESTS_FILE.exists():
        raise FileNotFoundError(REQUESTS_FILE)

    return pd.read_csv(REQUESTS_FILE)


def normalize_text(value: Any) -> str:
    if value is None:
        return ""

    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass

    return str(value).strip().lower()


# ============================================================
# REPORT DATE FILTER
# ============================================================

def filter_available_by_report_date(
    df: pd.DataFrame,
    as_of: pd.Timestamp,
    date_column: str
) -> tuple[pd.DataFrame, int]:

    if date_column not in df.columns:
        return df.iloc[0:0].copy(), len(df)

    dates = date_series(df, date_column)

    valid = dates.notna() & (dates <= as_of)

    return (
        df.loc[valid].copy(),
        int((~valid).sum())
    )


# ============================================================
# PRIMARY OUTCOME SETTLEMENT STATUS
# ============================================================

def add_outcome_status(
    df: pd.DataFrame,
    as_of: pd.Timestamp
) -> pd.DataFrame:

    result = df.copy()

    if "settles_on" not in result.columns:
        result["evidence_status"] = "confirmed"
        return result

    settlement_dates = date_series(
        result, "settles_on"
    )

    result["evidence_status"] = "confirmed"

    result.loc[
        settlement_dates.notna()
        & (settlement_dates > as_of),
        "evidence_status"
    ] = "pending"

    return result


# ============================================================
# PRIMARY OUTCOME DEFINITION CLASSIFICATION
# ============================================================

def classify_primary_definition(
    value: Any
) -> tuple[int, str]:

    definition = normalize_text(value)

    # Missing definitions are not automatically invalid.
    # They are treated as ordinary snapshots, subject to
    # replacement and duplicate-selection checks.

    if definition in (
        "",
        "not provided",
        "none",
        "nan",
        "null"
    ):
        return 1, "ordinary_definition_missing"

    # Explicit final or authoritative measurement definitions.
    authoritative_phrases = (
        "final unique qualifying outcomes",
        "final attributed outcome",
        "signed review replacing",
        "signed seven-day reconciliation",
        "signed return reconciliation",
        "final reconciliation",
        "final reconciled",
        "after reconciliation",
    )

    if any(
        phrase in definition
        for phrase in authoritative_phrases
    ):
        return 3, "authoritative_final_or_signed"

    # Explicit provisional, unresolved, or operational reports.
    provisional_phrases = (
        "qualification review still open",
        "migration reconciliation pending",
        "provisional",
        "operational dashboard",
        "repeated households",
        "pending model checks",
        "rolling 14-day",
        "cumulative snapshot",
        "reconciliation pending",
    )

    if any(
        phrase in definition
        for phrase in provisional_phrases
    ):
        return 0, "provisional_or_unresolved"

    # An unfamiliar nonempty definition requires inspection.
    # Do not automatically promote it to a confirmed outcome.
    return 0, "definition_needs_manual_review"


# ============================================================
# PRIMARY OUTCOME AUTHORITY AND DUPLICATE SELECTION
# ============================================================

def select_primary_outcomes(
    reports: pd.DataFrame,
    as_of: pd.Timestamp,
    requested_event: str
) -> pd.DataFrame:

    result = reports.copy()

    result["primary_measurement_status"] = (
        "not_requested_event"
    )

    result["primary_report_selected"] = False

    result["primary_selection_reason"] = None

    if result.empty:
        return result

    # Only inspect the requested success event.
    matching_event = (
        result["event"].map(normalize_text)
        == normalize_text(requested_event)
    )

    # Primary success events must be outcome-stage records.
    if "stage" in result.columns:
        matching_event = (
            matching_event
            & (
                result["stage"].map(normalize_text)
                == "outcome"
            )
        )

    if not matching_event.any():
        return result

    # Classify measurement definitions.
    if "measurement_definition" in result.columns:
        classifications = result[
            "measurement_definition"
        ].map(classify_primary_definition)
    else:
        classifications = pd.Series(
            [
                (1, "ordinary_definition_missing")
                for _ in range(len(result))
            ],
            index=result.index
        )

    result["_authority_rank"] = classifications.map(
        lambda item: item[0]
    )

    result["_classification_reason"] = classifications.map(
        lambda item: item[1]
    )

    # Dates and IDs are used only for deterministic selection.
    result["_reported_date_sort"] = pd.to_datetime(
        result["reported_on"],
        errors="coerce"
    )

    if "report_id" in result.columns:
        result["_report_id_sort"] = (
            result["report_id"].fillna("").astype(str)
        )
    else:
        result["_report_id_sort"] = ""

    # All requested-event reports start as superseded.
    result.loc[
        matching_event,
        "primary_measurement_status"
    ] = "superseded"

    requested_rows = result.loc[
        matching_event
    ]

    # Select one report per delivery.
    # Never add duplicate report counts together.
    for delivery_id, group in requested_rows.groupby(
        "delivery_id",
        dropna=False
    ):

        ordered = group.sort_values(
            by=[
                "_authority_rank",
                "_reported_date_sort",
                "_report_id_sort",
            ],
            ascending=[
                False,
                False,
                False
            ],
            na_position="last"
        )

        selected_index = ordered.index[0]

        selected = result.loc[selected_index]

        result.loc[
            selected_index,
            "primary_report_selected"
        ] = True

        authority_rank = int(
            selected["_authority_rank"]
        )

        selection_reason = selected[
            "_classification_reason"
        ]

        settlement_date = pd.to_datetime(
            selected.get("settles_on"),
            errors="coerce"
        )

        # Explicit future settlement takes precedence.
        if (
            pd.notna(settlement_date)
            and settlement_date.normalize() > as_of
        ):

            status = "pending"

            selection_reason = (
                "selected_report_has_future_settlement"
            )

        elif authority_rank == 0:

            # Provisional or unfamiliar definitions cannot
            # be promoted to confirmed primary evidence.
            if (
                selection_reason
                == "provisional_or_unresolved"
            ):
                status = "provisional"
            else:
                status = "manual_review"

        else:

            count = pd.to_numeric(
                pd.Series([
                    selected.get("count")
                ]),
                errors="coerce"
            ).iloc[0]

            if pd.isna(count) or count < 0:

                status = "unavailable"

                selection_reason = (
                    "selected_report_has_missing_or_invalid_count"
                )

            else:

                status = "confirmed"

        result.loc[
            selected_index,
            "primary_measurement_status"
        ] = status

        result.loc[
            selected_index,
            "primary_selection_reason"
        ] = selection_reason

    # Explain why other reports were not selected.
    result.loc[
        matching_event
        & ~result["primary_report_selected"],
        "primary_selection_reason"
    ] = (
        "superseded_by_higher_priority_or_later_report"
    )

    # Remove internal helper columns.
    result.drop(
        columns=[
            "_authority_rank",
            "_classification_reason",
            "_reported_date_sort",
            "_report_id_sort",
        ],
        inplace=True,
        errors="ignore"
    )

    return result


# ============================================================
# SECONDARY METRIC VALIDATION
# ============================================================

def add_secondary_status(
    reports: pd.DataFrame,
    delivery: pd.DataFrame,
    as_of: pd.Timestamp,
    requested_metric: str
) -> tuple[pd.DataFrame, dict]:

    result = reports.copy()

    if result.empty:

        result["evidence_status"] = pd.Series(
            dtype="object"
        )

        result["calculated_rate"] = pd.Series(
            dtype="float64"
        )

        return result, {
            "requested_metric": requested_metric,
            "matching_reports": 0,
            "confirmed": 0,
            "pending": 0,
            "partial_window": 0,
            "unavailable": 0,
            "other_metric_reports_excluded": 0,
        }

    # Match the exact protected metric requested by the case.
    result["_metric_normalized"] = (
        result["metric"].map(normalize_text)
    )

    requested_normalized = normalize_text(
        requested_metric
    )

    matching_metric = (
        result["_metric_normalized"]
        == requested_normalized
    )

    other_metric_count = int(
        (~matching_metric).sum()
    )

    result = result.loc[
        matching_metric
    ].copy()

    result.drop(
        columns=["_metric_normalized"],
        inplace=True
    )

    # Convert measurement values.
    result["numerator_numeric"] = pd.to_numeric(
        result["numerator"],
        errors="coerce"
    )

    result["denominator_numeric"] = pd.to_numeric(
        result["denominator"],
        errors="coerce"
    )

    result["window_days_numeric"] = pd.to_numeric(
        result["window_days"],
        errors="coerce"
    )

    # Attach delivery date.
    delivery_dates = delivery[
        ["delivery_id", "delivery_date"]
    ].copy()

    delivery_dates["delivery_date_parsed"] = (
        pd.to_datetime(
            delivery_dates["delivery_date"],
            errors="coerce"
        ).dt.normalize()
    )

    result = result.merge(
        delivery_dates[
            ["delivery_id", "delivery_date_parsed"]
        ],
        on="delivery_id",
        how="left"
    )

    # Calculate elapsed time.
    elapsed_days = (
        as_of - result["delivery_date_parsed"]
    ).dt.days

    result["elapsed_days_as_of"] = elapsed_days

    result["window_complete_as_of"] = (
        result["delivery_date_parsed"].notna()
        & result["window_days_numeric"].notna()
        & (
            elapsed_days
            >= result["window_days_numeric"]
        )
        & (elapsed_days >= 0)
    )

    # Validate numerator and denominator.
    valid_values = (
        result["numerator_numeric"].notna()
        & result["denominator_numeric"].notna()
        & (result["numerator_numeric"] >= 0)
        & (result["denominator_numeric"] > 0)
        & (
            result["numerator_numeric"]
            <= result["denominator_numeric"]
        )
    )

    result["valid_measurement_values"] = (
        valid_values
    )

    # Calculate rate only for valid measurements.
    result["calculated_rate"] = None

    result.loc[
        valid_values,
        "calculated_rate"
    ] = (
        result.loc[
            valid_values,
            "numerator_numeric"
        ]
        / result.loc[
            valid_values,
            "denominator_numeric"
        ]
    )

    # Settlement dates.
    if "settles_on" in result.columns:

        settlement_dates = pd.to_datetime(
            result["settles_on"],
            errors="coerce"
        ).dt.normalize()

    else:

        settlement_dates = pd.Series(
            pd.NaT,
            index=result.index
        )

    result["settlement_date_parsed"] = (
        settlement_dates
    )

    # Status precedence:
    # 1. Future settlement -> pending.
    # 2. Incomplete measurement window -> partial.
    # 3. Missing or invalid values -> unavailable.
    # 4. Valid values and complete window -> confirmed.

    result["evidence_status"] = "unavailable"

    future_settlement = (
        settlement_dates.notna()
        & (settlement_dates > as_of)
    )

    result.loc[
        future_settlement,
        "evidence_status"
    ] = "pending"

    result.loc[
        ~future_settlement
        & ~result["window_complete_as_of"],
        "evidence_status"
    ] = "partial_window"

    result.loc[
        ~future_settlement
        & result["window_complete_as_of"]
        & valid_values,
        "evidence_status"
    ] = "confirmed"

    summary = {
        "requested_metric": requested_metric,
        "matching_reports": len(result),

        "confirmed": int(
            (
                result["evidence_status"]
                == "confirmed"
            ).sum()
        ),

        "pending": int(
            (
                result["evidence_status"]
                == "pending"
            ).sum()
        ),

        "partial_window": int(
            (
                result["evidence_status"]
                == "partial_window"
            ).sum()
        ),

        "unavailable": int(
            (
                result["evidence_status"]
                == "unavailable"
            ).sum()
        ),

        "other_metric_reports_excluded": (
            other_metric_count
        ),
    }

    # Remove internal helper columns.
    result.drop(
        columns=[
            "delivery_date_parsed",
            "settlement_date_parsed",
        ],
        inplace=True,
        errors="ignore"
    )

    return result, summary


# ============================================================
# CASE EVIDENCE RETRIEVAL
# ============================================================

def retrieve_case(
    request: dict,
    tables: dict
) -> dict:

    case_id = str(request["case_id"])
    campaign_id = str(request["campaign_id"])

    as_of = pd.to_datetime(
        request["as_of"],
        errors="raise"
    ).normalize()

    requested_secondary_metric = str(
        request.get("secondary_metric", "")
    )

    requested_success_event = str(
        request.get("success_event", "")
    )

    # --------------------------------------------------------
    # 1. Case scopes
    # --------------------------------------------------------

    scopes = tables["scopes"]

    case_scopes = scopes[
        scopes["case_id"].astype(str) == case_id
    ].copy()

    scope_ids = set(
        case_scopes["scope_id"].dropna().astype(str)
    )

    # --------------------------------------------------------
    # 2. Campaign ads
    # --------------------------------------------------------

    ads = tables["ads"]

    campaign_ads = ads[
        ads["campaign_id"].astype(str) == campaign_id
    ].copy()

    ad_ids = set(
        campaign_ads["ad_id"].dropna().astype(str)
    )

    # --------------------------------------------------------
    # 3. Delivery records available by as_of
    # --------------------------------------------------------

    delivery = tables["delivery"]

    matching_delivery = delivery[
        delivery["scope_id"].astype(str).isin(scope_ids)
        & delivery["ad_id"].astype(str).isin(ad_ids)
    ].copy()

    delivery_dates = date_series(
        matching_delivery,
        "delivery_date"
    )

    valid_delivery = (
        delivery_dates.notna()
        & (delivery_dates <= as_of)
    )

    case_delivery = matching_delivery.loc[
        valid_delivery
    ].copy()

    excluded_deliveries = int(
        (~valid_delivery).sum()
    )

    delivery_ids = set(
        case_delivery["delivery_id"].dropna().astype(str)
    )

    # --------------------------------------------------------
    # 4. Primary outcome reports
    # --------------------------------------------------------

    matching_outcomes = tables["outcomes"][
        tables["outcomes"]["delivery_id"].astype(str).isin(
            delivery_ids
        )
    ].copy()

    case_outcomes, excluded_outcomes = (
        filter_available_by_report_date(
            matching_outcomes,
            as_of,
            "reported_on"
        )
    )

    case_outcomes = add_outcome_status(
        case_outcomes,
        as_of
    )

    case_outcomes = select_primary_outcomes(
        case_outcomes,
        as_of,
        requested_success_event
    )

    # --------------------------------------------------------
    # 5. Secondary reports
    # --------------------------------------------------------

    matching_secondary = tables["secondary"][
        tables["secondary"]["delivery_id"].astype(str).isin(
            delivery_ids
        )
    ].copy()

    known_secondary, excluded_secondary = (
        filter_available_by_report_date(
            matching_secondary,
            as_of,
            "reported_on"
        )
    )

    case_secondary, secondary_summary = (
        add_secondary_status(
            known_secondary,
            case_delivery,
            as_of,
            requested_secondary_metric
        )
    )

    # --------------------------------------------------------
    # 6. Ad limits known by as_of
    # --------------------------------------------------------

    matching_limits = tables["limits"][
        tables["limits"]["scope_id"].astype(str).isin(
            scope_ids
        )
        & tables["limits"]["ad_id"].astype(str).isin(
            ad_ids
        )
    ].copy()

    case_limits, excluded_limits = (
        filter_available_by_report_date(
            matching_limits,
            as_of,
            "reported_on"
        )
    )

    # --------------------------------------------------------
    # 7. A/B tests known by as_of
    # --------------------------------------------------------

    matching_ab = tables["ab_tests"][
        tables["ab_tests"]["delivery_id"].astype(str).isin(
            delivery_ids
        )
    ].copy()

    case_ab, excluded_ab = (
        filter_available_by_report_date(
            matching_ab,
            as_of,
            "reported_on"
        )
    )

    # --------------------------------------------------------
    # 8. Video evidence known by as_of
    # --------------------------------------------------------

    matching_video = tables["video"][
        tables["video"]["delivery_id"].astype(str).isin(
            delivery_ids
        )
    ].copy()

    case_video, excluded_video = (
        filter_available_by_report_date(
            matching_video,
            as_of,
            "reported_on"
        )
    )

    # --------------------------------------------------------
    # 9. Eligibility
    # --------------------------------------------------------

    eligible_scope_count = 0

    if "eligible" in case_scopes.columns:

        eligible_scope_count = int(
            (
                pd.to_numeric(
                    case_scopes["eligible"],
                    errors="coerce"
                ) == 1
            ).sum()
        )

    # --------------------------------------------------------
    # 10. Primary outcome counts
    # --------------------------------------------------------

    primary_status = (
        case_outcomes["primary_measurement_status"]
    )

    primary_confirmed = int(
        (primary_status == "confirmed").sum()
    )

    primary_pending = int(
        (primary_status == "pending").sum()
    )

    primary_provisional = int(
        (primary_status == "provisional").sum()
    )

    primary_manual_review = int(
        (primary_status == "manual_review").sum()
    )

    primary_unavailable = int(
        (primary_status == "unavailable").sum()
    )

    primary_superseded = int(
        (primary_status == "superseded").sum()
    )

    primary_selected = int(
        case_outcomes["primary_report_selected"].sum()
    )

    # --------------------------------------------------------
    # 11. Return case evidence
    # --------------------------------------------------------

    return {

        "case_id": case_id,

        "campaign_id": campaign_id,

        "as_of": as_of.strftime("%Y-%m-%d"),

        "decision_deadline": safe_value(
            request.get("decision_deadline")
        ),

        "request": {
            str(k): safe_value(v)
            for k, v in request.items()
        },

        "evidence_counts": {

            "scopes": len(case_scopes),

            "eligible_scopes": eligible_scope_count,

            "ads": len(campaign_ads),

            "deliveries_available_by_as_of": len(
                case_delivery
            ),

            "outcome_reports_known_by_as_of": len(
                case_outcomes
            ),

            "primary_reports_selected": primary_selected,

            "confirmed_outcome_reports": primary_confirmed,

            "pending_outcome_reports": primary_pending,

            "provisional_outcome_reports": primary_provisional,

            "manual_review_outcome_reports": (
                primary_manual_review
            ),

            "unavailable_primary_outcome_reports": (
                primary_unavailable
            ),

            "superseded_primary_outcome_reports": (
                primary_superseded
            ),

            "secondary_reports_matching_requested_metric": (
                len(case_secondary)
            ),

            "confirmed_secondary_reports": (
                secondary_summary["confirmed"]
            ),

            "pending_secondary_reports": (
                secondary_summary["pending"]
            ),

            "partial_window_secondary_reports": (
                secondary_summary["partial_window"]
            ),

            "unavailable_secondary_reports": (
                secondary_summary["unavailable"]
            ),

            "ad_limits_known_by_as_of": len(case_limits),

            "ab_tests_known_by_as_of": len(case_ab),

            "video_records_known_by_as_of": len(case_video),
        },

        "primary_measurement_audit": {

            "requested_success_event": (
                requested_success_event
            ),

            "selection_rule": (
                "One authoritative report per delivery. "
                "Final and signed reconciliations take priority "
                "over ordinary snapshots. Provisional and "
                "unfamiliar definitions are not confirmed."
            ),

            "selected_reports": primary_selected,

            "confirmed": primary_confirmed,

            "pending": primary_pending,

            "provisional": primary_provisional,

            "manual_review": primary_manual_review,

            "unavailable": primary_unavailable,

            "superseded": primary_superseded,
        },

        "secondary_metric_audit": secondary_summary,

        "excluded_counts": {

            "future_or_undated_deliveries": (
                excluded_deliveries
            ),

            "future_or_undated_outcome_reports": (
                excluded_outcomes
            ),

            "future_or_undated_secondary_reports": (
                excluded_secondary
            ),

            "other_secondary_metrics_excluded": (
                secondary_summary[
                    "other_metric_reports_excluded"
                ]
            ),

            "future_or_undated_ad_limits": (
                excluded_limits
            ),

            "future_or_undated_ab_tests": (
                excluded_ab
            ),

            "future_or_undated_video_records": (
                excluded_video
            ),
        },

        "evidence": {

            "scopes": dataframe_records(case_scopes),

            "ads": dataframe_records(campaign_ads),

            "deliveries": dataframe_records(case_delivery),

            "outcome_reports": dataframe_records(
                case_outcomes
            ),

            "secondary_reports": dataframe_records(
                case_secondary
            ),

            "ad_limits": dataframe_records(case_limits),

            "ab_tests": dataframe_records(case_ab),

            "video_segment_metrics": dataframe_records(
                case_video
            ),
        },
    }


# ============================================================
# VALIDATION
# ============================================================

def validate_case(evidence: dict) -> list[str]:

    errors = []

    case_id = evidence["case_id"]

    as_of = pd.Timestamp(
        evidence["as_of"]
    )

    # --------------------------------------------------------
    # Validate all evidence dates
    # --------------------------------------------------------

    for section in (
        "deliveries",
        "outcome_reports",
        "secondary_reports",
        "ad_limits",
        "ab_tests",
        "video_segment_metrics",
    ):

        for record in evidence["evidence"][section]:

            date_column = (
                "delivery_date"
                if section == "deliveries"
                else "reported_on"
            )

            value = record.get(date_column)

            if value is None:

                errors.append(
                    f"{case_id}: missing {date_column} "
                    f"in {section}"
                )

                continue

            record_date = pd.to_datetime(
                value,
                errors="coerce"
            )

            if (
                pd.isna(record_date)
                or record_date.normalize() > as_of
            ):

                errors.append(
                    f"{case_id}: future or invalid "
                    f"{date_column} in {section}"
                )

    # --------------------------------------------------------
    # Validate primary outcome selection
    # --------------------------------------------------------

    primary_records = [
        record
        for record in evidence["evidence"]["outcome_reports"]
        if record.get("primary_measurement_status")
        != "not_requested_event"
    ]

    selected_records = [
        record
        for record in primary_records
        if record.get("primary_report_selected") is True
    ]

    # At most one selected report per delivery.
    selected_delivery_ids = [
        record.get("delivery_id")
        for record in selected_records
    ]

    if len(selected_delivery_ids) != len(
        set(selected_delivery_ids)
    ):

        errors.append(
            f"{case_id}: multiple selected primary reports "
            "for the same delivery"
        )

    allowed_primary_statuses = (
        "confirmed",
        "pending",
        "provisional",
        "manual_review",
        "unavailable",
        "superseded",
    )

    for record in primary_records:

        status = record.get(
            "primary_measurement_status"
        )

        if status not in allowed_primary_statuses:

            errors.append(
                f"{case_id}: invalid primary measurement status"
            )

        if (
            record.get("primary_report_selected") is False
            and status != "superseded"
        ):

            errors.append(
                f"{case_id}: unselected primary report "
                "does not have superseded status"
            )

        if (
            status == "confirmed"
            and record.get("count") is None
        ):

            errors.append(
                f"{case_id}: confirmed primary report "
                "has a missing count"
            )

    # --------------------------------------------------------
    # Validate secondary measurements
    # --------------------------------------------------------

    for record in evidence["evidence"]["secondary_reports"]:

        if record.get("evidence_status") not in (
            "confirmed",
            "pending",
            "partial_window",
            "unavailable",
        ):

            errors.append(
                f"{case_id}: invalid secondary evidence status"
            )

        if (
            record.get("evidence_status") == "confirmed"
            and record.get("calculated_rate") is None
        ):

            errors.append(
                f"{case_id}: confirmed secondary report "
                "has no calculated rate"
            )

    return errors


# ============================================================
# MAIN
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Date-aware campaign evidence retrieval "
            "with primary outcome authority selection."
        )
    )

    parser.add_argument(
        "--sample-size",
        type=int,
        default=5
    )

    parser.add_argument(
        "--case-id",
        default=None
    )

    args = parser.parse_args()

    if args.sample_size <= 0:

        raise ValueError(
            "--sample-size must be greater than zero"
        )

    RESULTS.mkdir(
        parents=True,
        exist_ok=True
    )

    print("=" * 70)

    print(
        "STEP 30D - AUTHORITATIVE DATE-AWARE EVIDENCE RETRIEVAL"
    )

    print("=" * 70)

    requests = load_requests()

    tables = read_database_tables()

    print(
        f"\nMarketing requests: {len(requests)}"
    )

    for key, table in tables.items():

        print(
            f"{key:12s}: {len(table)} records"
        )

    # --------------------------------------------------------
    # Select cases
    # --------------------------------------------------------

    if args.case_id:

        selected = requests[
            requests["case_id"].astype(str)
            == args.case_id
        ]

        if selected.empty:

            raise ValueError(
                f"Case not found: {args.case_id}"
            )

    else:

        selected = requests.head(
            args.sample_size
        )

    results = []

    errors = []

    print(
        f"\nProcessing {len(selected)} request(s)..."
    )

    # --------------------------------------------------------
    # Process every selected request
    # --------------------------------------------------------

    for _, row in selected.iterrows():

        evidence = retrieve_case(
            row.to_dict(),
            tables
        )

        case_errors = validate_case(
            evidence
        )

        errors.extend(case_errors)

        results.append(evidence)

        counts = evidence["evidence_counts"]

        print(
            f"\n{evidence['case_id']}: "
            f"{counts['deliveries_available_by_as_of']} deliveries"
        )

        print(
            "  Primary outcomes: "
            f"{counts['confirmed_outcome_reports']} confirmed, "
            f"{counts['pending_outcome_reports']} pending, "
            f"{counts['provisional_outcome_reports']} provisional, "
            f"{counts['manual_review_outcome_reports']} manual review"
        )

        print(
            "  Primary reports selected: "
            f"{counts['primary_reports_selected']}"
        )

        print(
            "  Superseded primary reports: "
            f"{counts['superseded_primary_outcome_reports']}"
        )

        print(
            "  Requested secondary metric: "
            f"{evidence['secondary_metric_audit']['requested_metric']}"
        )

        print(
            "  Secondary reports: "
            f"{counts['confirmed_secondary_reports']} confirmed, "
            f"{counts['pending_secondary_reports']} pending, "
            f"{counts['partial_window_secondary_reports']} partial, "
            f"{counts['unavailable_secondary_reports']} unavailable"
        )

        if case_errors:

            print(
                f"  Validation warnings: {len(case_errors)}"
            )

    # --------------------------------------------------------
    # Calculate excluded record totals
    # --------------------------------------------------------

    excluded_totals = {}

    for item in results:

        for key, value in item["excluded_counts"].items():

            excluded_totals[key] = (
                excluded_totals.get(key, 0)
                + value
            )

    # --------------------------------------------------------
    # Build output
    # --------------------------------------------------------

    output = {

        "step": 30,

        "status": (
            "completed_with_warnings"
            if errors
            else "completed"
        ),

        "date_filtering": {

            "cutoff_field": "as_of",

            "delivery_date_rule": (
                "delivery_date <= as_of"
            ),

            "report_date_rule": (
                "reported_on <= as_of"
            ),

            "settlement_rule": (
                "Future settlement means pending. "
                "A blank settlement date does not by itself "
                "prevent confirmation."
            ),

            "primary_outcome_selection_rule": (
                "One report per delivery for the requested "
                "success event. Explicit final and signed "
                "reconciliations take priority. Later ordinary "
                "snapshots replace earlier ordinary snapshots. "
                "Provisional and unfamiliar definitions are "
                "not automatically confirmed. Duplicate reports "
                "are never summed."
            ),

            "secondary_metric_rule": (
                "Only the exact requested secondary metric "
                "is retained."
            ),

            "secondary_window_rule": (
                "The delivery-to-as_of elapsed days must cover "
                "the required window."
            ),

            "missing_value_rule": (
                "Missing or invalid numerator, denominator, "
                "and primary outcome counts are never treated "
                "as zero."
            ),
        },

        "processed_cases": len(results),

        "validation_errors": errors,

        "excluded_record_totals": excluded_totals,

        "cases": results,
    }

    # --------------------------------------------------------
    # Save JSON
    # --------------------------------------------------------

    with OUTPUT_FILE.open(
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            output,
            file,
            indent=2,
            ensure_ascii=False
        )

    # --------------------------------------------------------
    # Final summary
    # --------------------------------------------------------

    print("\n" + "=" * 70)

    print(
        "STEP 30D SUMMARY"
    )

    print("=" * 70)

    print(
        f"Cases processed: {len(results)}"
    )

    print(
        f"Validation errors: {len(errors)}"
    )

    print(
        f"Output: {OUTPUT_FILE}"
    )

    print("\nExcluded records:")

    for key, value in excluded_totals.items():

        print(
            f"{key}: {value}"
        )

    if errors:

        print(
            "\nVALIDATION WARNINGS:"
        )

        for error in errors:

            print(
                "-",
                error
            )

    else:

        print(
            "\nVALIDATION: PASSED"
        )

    print(
        "\nSTEP 30D COMPLETE."
    )


if __name__ == "__main__":

    main()
