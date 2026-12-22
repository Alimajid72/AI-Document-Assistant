# AI Document Assistant

Give it a PDF, a scan or a photo. It reads the document, checks the data, answers your questions and saves everything to Excel. It runs on your own computer, with a FastAPI backend and its own interface.

![A scanned sample invoice. The program found that a line item is missing and asks for a check](docs/review.png)

## What it does

- **Reads any PDF and common picture formats:** JPG, PNG, WEBP, HEIC, AVIF, TIFF, BMP, GIF and more, in German and English. Turned pages and phone photos are straightened.
- **Finds the data:** supplier, invoice number, date, net, VAT, total, line items, bank transactions. With AI also a summary and the other details of any document.
- **Checks instead of guessing:** sums, VAT, dates, duplicates, scan quality. A value that the AI invents and that is not on the page goes to review.
- **Conversation (with AI):** ask in any language. Answers come with file, page and quote. The program checks that the quote is really there, and it does the arithmetic itself. Without AI, it shows the best matching passages.
- **Keeps your work:** documents, corrections and the conversation are still there after a restart.
- **Works on phone, tablet and laptop:** on a phone you can photograph a document, swipe through pages and add the program to the home screen.
- **Excel, CSV and JSON:** real numbers and dates, your own column layout for each client.

## Start on Windows

1. Install [Python 3.11](https://www.python.org/downloads/) and Tesseract OCR: `winget install UB-Mannheim.TesseractOCR`
2. Double-click `Start.bat`. The first start takes a few minutes. The program then opens in your browser.
3. For the AI, create a key at [Google AI Studio](https://aistudio.google.com/apikey) and paste it under **Connect AI**.

Whole folder at once, can be stopped and continued:

```
.venv\Scripts\python -m docassistant input_folder output_folder
```

`--sample 5` reads only five files first. `--no-ai` keeps everything on the computer.

## Privacy

- **AI off:** nothing leaves the computer.
- **AI on:** document text, and pictures of scanned pages, go to Google Gemini. Use client documents only if the client agrees, and read Google's terms for your kind of key.
- The key is stored only in `.env`, which Git ignores. Original files are never changed.
- Your documents and results are kept in the `data` folder. Remove a document in the program to delete its copy.
- On your own computer the server answers only there. Online it answers only after sign-in. Requests from other websites are refused.

## Online, for one owner

Set `APP_HOST` (for example `docs.example.com`) and `APP_PASSWORD` (at least 12 characters), then run `python -m docassistant.web` behind HTTPS. The server needs Tesseract and a disk that keeps the `data` folder. This mode is tested on a computer, not yet on a hosting service.

## Back up and update

- **Back up:** close the program and copy the whole folder.
- **Update:** replace the code, but keep the `data` folder and `.env`. Delete `.venv\ready` if `requirements.txt` changed.

![A question, answered with the matching passage](docs/ask.png)

## Measured accuracy

Reading **without AI**, on invented invoices with four layouts in German and English:

| Set | Fields correct, digital | Fields correct, scanned | Accepted invoices with a mistake |
|---|---|---|---|
| 40 invoices used while building | 216 of 216 | 103 of 104 | 0 of 39 |
| 20 invoices kept aside | 104 of 104 | 55 of 56 | 0 of 19 |

The kept-aside invoices use the same four layouts, so real invoices will be harder. The AI reading has not been measured yet. Repeat the test with `python samples/make_samples.py` and `python evaluation/measure.py --held-back`.

## How it works

```
file -> text from the PDF, or OCR -> rules and AI -> every value proven on the page -> checks -> accepted or review
```

| Folder | Content |
|---|---|
| `docassistant/` | reading, OCR, extraction, checks, conversation, export |
| `docassistant/web.py`, `store.py` | FastAPI server, and SQLite database with a reading queue |
| `docassistant/static/` | the interface: HTML, CSS and JavaScript, without a framework |
| `samples/` | generator for invented documents with correct answers |
| `evaluation/` | accuracy measurement and reports |
| `tests/` | automatic tests: `pip install -r requirements-dev.txt`, then `python -m pytest` |

## Limits

Handwriting is not reliable. Without AI, only invoices and bank statements with common labels are turned into fields. "Accepted" means that all checks passed, not that a mistake is impossible.
