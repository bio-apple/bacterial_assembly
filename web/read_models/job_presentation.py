"""分析结果读模型：任务页结果视图与导出共用同一组装路径。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, ContextManager

from web.read_models.job_artifacts import (
    first_pipeline_text,
    input_facts,
    inputs_ready,
    load_fastp_documents,
    parse_comparison_text,
    pipeline_comparisons,
    pipeline_directories,
    fastp_html_file,
)
from web.read_models.job_serialize import JOB_STATUS_LABELS, column_value, serialize_job
from web.infra.pg import execute
from web.read_models.reports import (
    assemble_report_model,
    qc_sheet,
    resource_lines,
    result_sources_present,
    selected_assemblers,
)
from web.read_models.sample_display import display_value, sample_field_rows
from web.read_models.step_read_model import job_step_view


def linked_sample(connection: Callable[[], ContextManager], row: Mapping):
    sample_name = row["sample"]
    sample_row = None
    sample_id = column_value(row, "sample_id")
    batch_id = column_value(row, "sequencing_batch_id")
    batch = None
    with connection() as db:
        if sample_id:
            found = execute(
                db,
                "SELECT name, display_name, species_name, strain_code, sample_type, "
                "submitter, collected_on, notes FROM samples WHERE id = %s AND owner = %s",
                (sample_id, row["owner"]),
            ).fetchone()
            if found:
                sample_name = found["name"]
                sample_row = found
        if sample_id and batch_id:
            found_batch = execute(
                db,
                "SELECT r1_filename, r2_filename, r1_sha256, r2_sha256, batch_label, platform "
                "FROM sequencing_batches WHERE id = %s AND owner = %s AND sample_id = %s",
                (batch_id, row["owner"], sample_id),
            ).fetchone()
            if found_batch:
                batch = {
                    "r1_filename": found_batch["r1_filename"],
                    "r2_filename": found_batch["r2_filename"],
                    "r1_sha256": found_batch["r1_sha256"],
                    "r2_sha256": found_batch["r2_sha256"],
                    "batch_label": display_value(found_batch["batch_label"]),
                    "platform": display_value(found_batch["platform"]),
                }
    return sample_name, sample_field_rows(sample_name, sample_row), batch


def load_analysis_result(
    connection: Callable[[], ContextManager],
    row: Mapping,
    step_view: dict | None = None,
) -> dict[str, Any]:
    """Single disk+sample+failures assemble for 分析结果 consumers."""
    sample_name, sample_fields, batch = linked_sample(connection, row)
    directories = pipeline_directories(row["output_dir"])
    run_log = first_pipeline_text(directories, "run.log", 2 * 1024 * 1024)
    versions_text = first_pipeline_text(directories, "versions.txt", 1024 * 1024)
    fastp_documents = load_fastp_documents(directories)
    comparison_rows = parse_comparison_text(
        first_pipeline_text(directories, "comparison.tsv", 2 * 1024 * 1024)
    )
    view = step_view if step_view is not None else job_step_view(row)
    failures = view["failures"]
    assemblers = selected_assemblers(row["assemblers"])
    comparisons = pipeline_comparisons(
        row["output_dir"], assemblers, comparison_rows, directories
    )
    resources = resource_lines(row["threads"], run_log)
    report_ready = result_sources_present(
        versions_text, fastp_documents, comparison_rows, failures
    )
    return {
        "sample_name": sample_name,
        "sample_fields": sample_fields,
        "batch": batch,
        "directories": directories,
        "versions_text": versions_text,
        "fastp_documents": fastp_documents,
        "comparison_rows": comparison_rows,
        "assemblers": assemblers,
        "comparisons": comparisons,
        "resources": resources,
        "failures": failures,
        "step_view": view,
        "report_ready": report_ready,
        "inputs": input_facts(row),
        "inputs_available": inputs_ready(row),
    }


def job_detail(
    connection: Callable[[], ContextManager],
    row: Mapping,
    step_view: dict | None = None,
) -> dict:
    bundle = load_analysis_result(connection, row, step_view)
    comparisons = bundle["comparisons"]
    return {
        "sample_name": bundle["sample_name"],
        "sample_fields": bundle["sample_fields"],
        "sample_id": column_value(row, "sample_id"),
        "sequencing_batch_id": column_value(row, "sequencing_batch_id"),
        "batch": bundle["batch"],
        "inputs": bundle["inputs"],
        "parameters": {
            "assemblers": bundle["assemblers"] or [],
            "spades_kmers": row["spades_kmers"],
            "spades_careful": bool(row["spades_careful"]),
        },
        "resources": bundle["resources"],
        "comparison": comparisons[0],
        "comparisons": comparisons,
        "qc": qc_sheet(bundle["fastp_documents"]),
        "fastp_html": fastp_html_file(bundle["directories"]) is not None,
        "report_ready": bundle["report_ready"],
        "inputs_available": bundle["inputs_available"],
    }


def job_report_model(
    connection: Callable[[], ContextManager],
    row: Mapping,
    step_view: dict | None = None,
) -> dict | None:
    bundle = load_analysis_result(connection, row, step_view)
    if not bundle["report_ready"]:
        return None
    return assemble_report_model(
        sample_name=bundle["sample_name"],
        sample_fields=bundle["sample_fields"],
        status_label=JOB_STATUS_LABELS.get(row["status"], row["status"]),
        batch=bundle["batch"],
        inputs=bundle["inputs"],
        assemblers=bundle["assemblers"],
        spades_kmers=row["spades_kmers"],
        spades_careful=bool(row["spades_careful"]),
        resources=bundle["resources"],
        versions_text=bundle["versions_text"],
        fastp_documents=bundle["fastp_documents"],
        comparison_rows=bundle["comparison_rows"],
        job_error=row["error"],
        stage_failures=bundle["failures"],
        comparisons=bundle["comparisons"],
    )


def job_page_model(
    connection: Callable[[], ContextManager],
    row: Mapping,
) -> dict[str, Any]:
    """SSR 分析任务页: job + work items + progress + detail."""
    from web.read_models.queue_wait_read import queue_wait_for_job

    step_view = job_step_view(row)
    job = serialize_job(row)
    job["queue_wait"] = queue_wait_for_job(connection, row)
    return {
        "job": job,
        "work_items": step_view["work_items"],
        "progress": step_view["progress"],
        "detail": job_detail(connection, row, step_view),
    }


def job_monitor_payload(
    connection: Callable[[], ContextManager],
    row: Mapping,
    *,
    view: str = "details",
) -> dict:
    """Polling payload for 分析任务监视器 (details | results)."""
    from web.read_models.queue_wait_read import queue_wait_for_job

    step_view = job_step_view(row)
    job = serialize_job(row)
    job["progress"] = step_view["progress"]
    job["queue_wait"] = queue_wait_for_job(connection, row)
    if view == "details":
        job["work_items"] = step_view["work_items"]
        job["detail"] = job_detail(connection, row, step_view)
    else:
        job["work_items"] = []
        job["detail"] = None
    return job
