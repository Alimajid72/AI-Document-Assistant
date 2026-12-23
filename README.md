# AI Document Assistant

Upload almost any document: PDF, Word, Excel, PowerPoint, CSV, text, a scan or a photo. You see the document on one side and its data on the other. You can ask about it by typing or by voice, discuss it with the AI, and save the results. Every browser tab gets its own private, empty workspace, which is deleted after the tab is closed. FastAPI backend, own web interface.

![The start page](docs/start.png)

![A rental agreement with a question, the answer with quotes, and advice marked as the view of the AI](docs/ask.png)

## How to use it

1. **Upload** a file, or take a photo on the phone. One document opens by itself, several appear in the list.
2. **See the data:** summary, names, dates, amounts and tables. Each value links to its page.
3. **Ask and save:** open “Ask AI” next to the document, and save the data or the conversation.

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
- **Advice (with AI):** ask for an explanation, an opinion or a solution, or disagree. The AI’s own view stands in a separate box, never mixed with what the document says.
- **Background knowledge (optional):** if the answer is not in the document, the program can look on Wikipedia and shows the link and a checked quote. It is off until the owner enters a contact in `.env`, because Wikipedia asks for one. This is general information and may not fit your case.
- **Voice in English and Urdu:** your words appear while you speak. Nothing is sent until you press Send. This uses the speech recognition of the browser (Chrome, Edge or Safari).
- **Tables:** totals, averages and ranges of Excel and CSV columns are calculated by the program, not by the AI.
- **Works on phone, tablet and laptop**, in light and dark.
- **Save the results:** one document or all as Excel, CSV or JSON, with your own column layout, and the conversation as text.
- **Nothing stays:** see below.

## Private workspaces

- Each tab has its own workspace with a secret name. Another tab or visitor cannot see it.
- Refreshing the page keeps the work. After the tab is closed, everything is deleted within about 75 seconds.
- If the browser crashes or a phone stops the page, it is deleted after 15 minutes. A page that nobody uses is emptied after 60 minutes.
- Results are kept in memory, and the files in a temporary folder that is emptied at every start and stop of the program.
- “Delete everything” does it at once. So save what you need.

![A scanned invoice. One amount could not be proven on the page, so the program asks for a check](docs/review.png)

![All documents of one workspace](docs/documents.png)

![An Excel file with totals calculated by the program](docs/excel.png)

![The program on a phone screen](docs/phone.png)

The screenshots show the real program with invented sample documents.

## Start on Windows

1. Install [Python 3.11](https://www.python.org/downloads/) and Tesseract OCR: `winget install UB-Mannheim.TesseractOCR`
2. Double-click `Start.bat`. The first start takes a few minutes. The program then opens in your browser.
3. For the AI, create a key at [Google AI Studio](https://aistudio.google.com/apikey) and paste it under **Settings**.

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
- Documents and results are deleted as described under “Private workspaces”. The program cannot delete what Google received through the AI.
- **Wikipedia, if switched on:** only general search words and your contact are sent. The AI is told to leave out private details, and the program blocks numbers, links and email addresses.
- On your own computer the server answers only there. Requests from other websites are refused.

## Online, for visitors

Set `APP_HOST` (for example `docs.example.com`) and run `python -m docassistant.web` behind HTTPS, as one process. Set `APP_PASSWORD` (at least 12 characters) only if visitors should sign in. The server needs Tesseract.

Every AI request uses the key of the owner, so there are limits: 40 AI requests for each workspace and 300 for each day (`AI_PER_VISIT`, `AI_PER_DAY`), and 20 files with 25 MB and 50 pages each. Visitors cannot change the key. This mode is tested on a computer, not yet on a hosting service.

## Update

Replace the code, but keep `.env`. Delete `.venv\ready` if `requirements.txt` changed.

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
| `docassistant/web.py`, `store.py` | FastAPI server, and the temporary workspaces with a reading queue |
| `docassistant/static/` | the interface: HTML, CSS and JavaScript, without a framework |
| `samples/` | generator for invented documents with correct answers |
| `evaluation/` | accuracy measurement and reports |
| `tests/` | automatic tests: `pip install -r requirements-dev.txt`, then `python -m pytest` |

## What I used and why

| Used | Reason |
|---|---|
| **FastAPI** | Reading a file takes time. The server answers at once and shows the progress while the work goes on in the background. |
| **Rules first, then Gemini** | Fixed rules read common invoices without cost. The AI adds summaries, details of any document and answers. |
| **Tesseract and OpenCV** | OpenCV straightens photos and scans, then Tesseract reads the text on the computer itself. |
| **Checked quotes and Python Decimal** | A quote is shown only if it really stands in the file. Python adds the amounts exactly, because a language model can miscalculate. |
| **Memory instead of a database** | Documents are private. Each tab has its own workspace, and nothing needs to stay after it is closed. |
| **HTML, CSS and JavaScript** | A small interface without a framework loads quickly and works on phone, tablet and laptop. |

## Limits

Handwriting is not reliable. Without AI, only invoices and bank statements with common labels are turned into fields. "Accepted" means that all checks passed, not that a mistake is impossible.
