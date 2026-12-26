"""Schema checks for structure annotations only. Never forward coordinates to inference."""

from xml.etree import ElementTree


def pubtables_xml(raw):
    if len(raw) > 8_000_000 or b"<!" in raw:
        raise ValueError("Unsupported XML declarations or size")
    root = ElementTree.fromstring(raw)
    if root.tag != "annotation" or not root.findtext("filename"):
        raise ValueError("Not a structure annotation")
    w, h = (int(root.findtext("size/" + k)) for k in ("width", "height"))
    labels = []
    for obj in root.findall("object"):
        x, y, x2, y2 = [
            float(obj.findtext("bndbox/" + k)) for k in ("xmin", "ymin", "xmax", "ymax")
        ]
        if not 0 <= x < x2 <= w or not 0 <= y < y2 <= h or not obj.findtext("name"):
            raise ValueError("Invalid structure region")
        labels.append(obj.findtext("name"))
    if not {"table", "table row", "table column"} <= set(labels):
        raise ValueError("Insufficient structure")
    return labels


def pubtables_cells(table):
    if (
        table["exclude_for_structure"]
        or not table["structure_id"]
        or not table["cells"]
    ):
        raise ValueError("Table excluded by provider")
    positions = {}
    for cell in table["cells"]:
        rows, cols = cell["row_nums"], cell["column_nums"]
        for indices in (rows, cols):
            if (
                not indices
                or min(indices) < 0
                or len(indices) > 500
                or indices != list(range(indices[0], indices[-1] + 1))
            ):
                raise ValueError("Invalid merged span")
        if type(cell["is_column_header"]) is not bool or not isinstance(
            cell["pdf_text_content"], str
        ):
            raise ValueError("Unknown cell")
        for i in rows:
            for j in cols:
                if (i, j) in positions:
                    raise ValueError("Overlapping cells")
                positions[i, j] = cell
    if len(positions) != (1 + max(i for i, j in positions)) * (
        1 + max(j for i, j in positions)
    ):
        raise ValueError("Missing cell")
    return positions


def grits(reference_html, prediction_html):
    """Caller provides Microsoft's pinned src directory on PYTHONPATH, no dynamic downloads."""
    from grits import grits_from_html

    return grits_from_html(reference_html, prediction_html)


def validate_documented_mcq(row):
    """Only the published common fields. This never enables IndicParam or ParamBench."""
    needed = [
        "unique_question_id",
        "question_text",
        "subject",
        "correct_answer",
        *["option_" + k for k in "abcd"],
    ]
    if any(k not in row or not str(row[k]).strip() for k in needed):
        raise ValueError("Unknown MCQ record")


def validate_coco_layout(data):
    ids = {i["id"] for i in data["images"]}
    classes = {c["id"] for c in data["categories"]}
    if not ids or not classes:
        raise ValueError("Empty COCO dataset")
    for a in data["annotations"]:
        if (
            a["category_id"] not in classes
            or a["image_id"] not in ids
            or len(a["bbox"]) != 4
            or min(a["bbox"][2:]) <= 0
        ):
            raise ValueError("Invalid COCO annotation")


def indicgov_teds(reference_html, prediction_html):
    """Evaluate an already matched table with the provider scorer, not a page-level score."""
    from indic_gov_bench.eval.scorer import compute_teds

    return {
        "teds": float(compute_teds(reference_html, prediction_html)),
        "teds_structure": float(
            compute_teds(reference_html, prediction_html, structure_only=True)
        ),
    }
