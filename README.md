# AI Document Assistant

Upload almost any document: PDF, Word, Excel, PowerPoint, CSV, text, a scan or a photo. The program reads it, shows the data inside next to the page, answers questions by typing or by voice, and saves everything as Excel. It runs on your own computer, with a FastAPI backend and its own web interface.

![The document list with six sample files](docs/documents.png)

## How to use it

1. **Upload** a file, or take a photo on the phone. One document opens by itself, several appear in the list.
2. **See the data:** summary, names, dates, amounts and tables. Each value links to its page.
3. **Ask or download:** type or speak a question, or save the data as Excel.

"Ready" means that no check found a problem. "Please check" names the value that you should compare with the page.

## Files it reads

| Kind | Formats |
|---|---|
| PDF | digital, scanned or mixed |
| Pictures and photos | JPG, PNG, WEBP, HEIC, AVIF, TIFF, BMP, GIF and more, also turned or at an angle |
| Office | Word (`.docx`, `.docm`), Excel (`.xlsx`, `.xlsm`), PowerPoint (`.pptx`, `.pptm`) |
| Data and text | CSV, TSV, TXT, Markdown, HTML, JSON, XML, LOG |

Old `.doc`, `.xls` and `.ppt` files, and files with a password, must be saved in the new format first. Pictures inside Office files are not read. Macros are never run.

## What it does

- **Finds the data:** supplier, invoice number, dates, net, VAT, total, line items, bank transactions, and with AI a summary and the other details of any document.
- **Checks instead of guessing:** sums, VAT, dates, duplicates, scan quality. A value that the AI gives but that is not on the page goes to review.
- **Conversation (with AI):** ask in any language. Answers come with file, page and quote. The program checks that the quote is really there and does the arithmetic itself. Without AI, it shows the best matching passages.
- **Voice in English and Urdu:** your words appear while you speak. Nothing is sent until you press Send. This uses the speech recognition of the browser (Chrome, Edge or Safari).
- **Tables:** totals, averages and ranges of Excel and CSV columns are calculated by the program, not by the AI.
- **Works on phone, tablet and laptop**, in light and dark.
- **Excel, CSV and JSON:** one document or all, with your own column layout for each client.

![A scanned invoice. One amount could not be proven on the page, so the program asks for a check](docs/review.png)

![Questions in English and Urdu, answered with file, page and quote](docs/ask.png)

![An Excel file with totals calculated by the program](docs/excel.png)

![The program on a phone screen](docs/phone.png)

The screenshots show the real program with invented sample documents.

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
- **Microphone:** the browser turns speech into text. Chrome and Edge send the sound to Google or Microsoft for this. The program itself stores no sound.
- The key is stored only in `.env`, which Git ignores. Original files are never changed.
- Your documents and results are kept in the `data` folder. Remove a document in the program to delete its copy.
- On your own computer the server answers only there. Online it answers only after sign-in. Requests from other websites are refused.

## Online, for one owner

Set `APP_HOST` (for example `docs.example.com`) and `APP_PASSWORD` (at least 12 characters), then run `python -m docassistant.web` behind HTTPS. The server needs Tesseract and a disk that keeps the `data` folder. This mode is tested on a computer, not yet on a hosting service.

## Back up and update

- **Back up:** close the program and copy the whole folder.
- **Update:** replace the code, but keep the `data` folder and `.env`. Delete `.venv\ready` if `requirements.txt` changed.

## Measured accuracy

On invented invoices with four layouts in German and English:

| Reading and set | Fields correct, digital | Fields correct, scanned | Accepted invoices with a mistake |
|---|---|---|---|
| Without AI, 40 invoices used while building | 216 of 216 | 103 of 104 | 0 of 39 |
| Without AI, 20 invoices kept aside | 104 of 104 | 55 of 56 | 0 of 19 |
| With AI, the same 20 invoices kept aside | 104 of 104 | 56 of 56 | 0 of 18 |

The kept-aside invoices use the same four layouts, so real invoices will be harder. With AI, two correct invoices were still sent to review, because a value could not be proven on the page. This test covers invoices only, not the written answers or other kinds of documents. Repeat it with `python samples/make_samples.py` and `python evaluation/measure.py --held-back`, with `--ai` for the AI.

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
