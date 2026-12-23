"""Sample questions for Patram 1.5 with Hugging Face Transformers: a single image across tasks (OCR, Markdown / JSON /
HTML, key-value extraction, question answering, multi-turn), OCR 3.0 and abstention.

The README shows how to load the model; this file holds the example function. From the repository folder:

    from examples.hf_examples import run_examples
    run_examples(model, processor, MODEL_ID, HF_TOKEN)

Each question is printed with the model's answer, and the answer to expect is in the comment under each question.
Greedy decoding (do_sample=False) is used. The sample files are read from `examples/assets/` (from the local folder if
`model_id` is a folder, otherwise downloaded from the Hub on first use).
"""
import os

import torch
from huggingface_hub import hf_hub_download
from PIL import Image

# Standard prompt templates. Parsing tasks were trained with several phrasings of the same request, so any of
# them works; the first of each list is used below.
TEMPLATES = {
    "ocr": [
        "give me ocr for this page", "Extract all text from this page.", "Read and transcribe all text on this page.",
        "Provide the OCR transcription for this page.", "Convert the text in this page image to plain text.",
        "Transcribe everything written on this page.", "What text appears on this page? Transcribe it exactly.",
        "Perform OCR on this document and return the plain text.",
    ],
    "markdown": [
        "Parse this document to Markdown.", "Convert this document into Markdown.",
        "Give me a Markdown transcription of this document.", "Render this page as Markdown.",
        "Transcribe this document as Markdown, preserving its structure.",
        "Convert the page image to Markdown format.", "Provide the Markdown version of this document.",
        "Turn this document into well-structured Markdown.",
    ],
    "json": [
        "Parse this document to JSON.", "Convert this document into JSON.", "Give me a JSON representation of this document.",
        "Extract this document's content as structured JSON.", "Parse the document into json.",
        "Convert the page image to JSON format.", "Provide a JSON parse of this document.",
        "Represent this document's content as JSON.",
    ],
    "html": ["Parse this document page to HTML code."],
    "chart_json": ["Parse this chart image to JSON."],
    "chart_code": ["Parse this chart image to Python Matplotlib code."],
    "diagram_json": ["Parse this diagram to JSON."],
    "diagram_mermaid": ["Parse this diagram image to Mermaid code."],
    "ui_html": ["Parse this UI screenshot to HTML code."],
    "key_value": ["Extract the {fields} as JSON."],
    "vqa": ["{question}"],  # any question, written as you would ask a person
}
T = {name: prompts[0] for name, prompts in TEMPLATES.items()}


def run_examples(model, processor, model_id="bharatgenai/Patram1.5-7B", token=None):
    """Ask the sample questions with an already loaded `model` and `processor`."""

    def asset(name):
        """Path of a sample file shipped in the model repository (downloaded on first use)."""
        if os.path.isdir(model_id):
            return os.path.join(model_id, "examples", "assets", name)
        return hf_hub_download(model_id, f"examples/assets/{name}", token=token)

    def img(name):
        return Image.open(asset(name)).convert("RGB")

    def ask(prompt, images=(), history=(), max_new_tokens=8192):
        """Ask one question about an image, print the question and the answer, and return the answer.
        `history` is an optional list of earlier (question, answer) pairs. The chat template writes the
        <|image|> placeholders, so you only list the images."""
        media = [{"type": "image"} for _ in images]
        turns = [*history, (prompt, None)]
        messages = []
        for i, (question, answer) in enumerate(turns):
            content = (media if i == 0 else []) + [{"type": "text", "text": question}]
            messages.append({"role": "user", "content": content})
            if answer is not None:
                messages.append({"role": "assistant", "content": answer})
        text = processor.tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        kwargs = {"images": list(images)} if images else {}
        inputs = processor(text=text, return_tensors="pt", **kwargs).to(model.device)
        with torch.inference_mode():
            out = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
        answer = processor.post_process_image_text_to_text(out[:, inputs["input_ids"].shape[1]:])[0].strip()
        print(f"\n>>> {prompt}\n{answer}")
        return answer

    bill, lab = img("electricity-bill.png"), img("lab-report.png")

    # ================================================================ 1. SINGLE IMAGE, ACROSS TASKS
    # ---------------------------------------------------------------- OCR
    ask(T["ocr"], [bill])
    # Expected: the page text in reading order, with layout markup (tables come back as HTML, graphics as
    # <img alt="..."/>), e.g.
    #   ABC Distribution Company Limited, New Delhi
    #   Your Electricity Bill
    #   Consumer Name: Mr. A. Kumar
    #   Consumer No: 1345271587
    #   Tariff Category: DOMESTIC (LT)
    #   ...
    #   Bill Period: 23.5.15 to 22.6.15

    # ---------------------------------------------------------------- Document to Markdown / JSON / HTML
    ask(T["markdown"], [lab])
    # Expected: "# LABORATORY TEST REPORT", then patient / sample / client details as lists, then the
    # "Complete Blood Count" table, e.g. | Hemoglobin | 14.5 | g/dL | 13.0 - 16.5 |

    ask(T["json"], [lab])
    # Expected: one JSON object with the same content as nested fields, e.g.
    #   {"patient_information": {"name": "Lyubochka Svetka", "sex_age": "Male / 41 Y ..."}, "sample_information": {...}, ...}

    ask(T["html"], [img("ncert-contents.png")], max_new_tokens=8192)
    # Expected: an <html> page that reproduces the textbook contents: "SECTION C : Literature", "Unit 1: Wit and
    # Wisdom", chapter titles with page numbers (e.g. "01. The Wit that Won Hearts" ... 77).

    # ---------------------------------------------------------------- Key-value extraction
    ask(T["key_value"].format(fields="consumer name, consumer number, tariff category, sanctioned load, "
                                     "bill period, units consumed and amount payable"), [bill])
    # Expected: {"Consumer Name": "Mr. A. Kumar", "Consumer No": "1345271587", "Tariff Category": "DOMESTIC (LT)",
    #            "Sanctioned Load/Demand": "7 KW", "Bill Period": "23.5.15 to 22.6.15",
    #            "Units Consumed": "696", "Amount Payable": "Rs.4842"}

    # ---------------------------------------------------------------- Question answering
    ask(T["vqa"].format(question="Is the haemoglobin normal?"), [lab])
    # Expected: Yes. Haemoglobin is 14.5 g/dL, inside the reference range of 13.0 - 16.5 g/dL.


    # ---------------------------------------------------------------- Multi-turn
    ask("And what is the tariff category?", [bill], history=[("Who is the consumer?", "Mr. A. Kumar, 14 A The Mall, Delhi.")])
    # Expected: DOMESTIC (LT)

    # ================================================================ 2. OCR 3.0
    ask("Only the previous and present meter readings, as JSON.", [bill])
    # Expected: {"present_reading": {"date": "22.6.15", "reading": 20522},
    #            "previous_reading": {"date": "23.5.15", "reading": 19826}}

    ask("Give me the energy charges table as Markdown.", [bill])
    # Expected: | Slabs per month | Rate (Rs/unit) | Units Consumed | Amount (Rs.) |
    #           | 0-100 | 4 | 100 | 400 |   | 101-200 | 5 | 100 | 500 |   | 201-300 | 6 | 100 | 600 |
    #           | 301 Above | 7 | 396 | 2772 |   (total 696 units, Rs. 4272)

    ask("How much do I pay, by when, and for how many units? JSON, dates as YYYY-MM-DD.", [bill])
    # Expected: {"amount": 4842, "due_date": "2015-07-15", "units_consumed": 696}


    # ================================================================ 3. ABSTENTION
    ask("What is the applicant's date of birth?", [img("uidai-form.png")])
    # Expected: it does not guess. It says the form is blank, so there is no date of birth to read, e.g.
    #   "The document does not contain the applicant's date of birth. The field is present but blank."
