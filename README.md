# AI Document Assistant

Upload almost any document: PDF, Word, Excel, PowerPoint, CSV, text, a scan or a photo. You see the document on one side and its data on the other. You can ask about it by typing or by voice, discuss it with the AI, and save the results. Every opened page gets its own private, empty workspace, which is deleted as soon as the page is closed or refreshed. FastAPI backend, own web interface.

![The start page](docs/start.png)

![A rental agreement next to its results: key points, and what is there and what is missing](docs/contract.png)

![A conversation about all documents: each answer names the document and the page, and can be saved, copied or deleted](docs/find.png)

![A rental agreement with a question: the answer with its quote, and references from Wikipedia in a separate box](docs/ask.png)

## Why I built it

The facts people need are spread over contracts, invoices, scans and tables. Searching them by hand is slow. An AI chatbot is faster, but it can state a wrong number with confidence, and private papers should not stay on somebody else's website. So this program shows the page and the quote behind an answer, compares each answer with the documents a second time, and deletes everything when the page is closed.

## How to use it

1. **Upload** any file at the top, or click a file type below. On the phone you can take a photo. One document opens by itself, several appear in the list.
2. **See the data:** summary, key points, what is missing, names, dates, amounts and tables. Each value links to its page.
3. **Ask and save:** open “Ask AI” next to the document, and save the result as Word, PDF or Excel. With several documents, one question on the start page covers all of them.

"Ready" means that no check found a problem. "Please check" names the value that you should compare with the page.

## Files it reads

| Kind | Formats |
|---|---|
| PDF | digital, scanned or mixed, filled in forms, text in pictures inside a page |
| Pictures and photos | JPG, PNG, WEBP, HEIC, AVIF, TIFF, BMP, GIF and more, also turned or at an angle |
| Office | Word (`.docx`, `.docm`), Excel (`.xlsx`, `.xlsm`), PowerPoint (`.pptx`, `.pptm`), OpenOffice and LibreOffice (`.odt`, `.ods`, `.odp`) |
| Data and text | CSV, TSV, TXT, RTF, e-mails (`.eml`), Markdown, HTML, JSON, XML, LOG |

Old `.doc`, `.xls` and `.ppt` files, and files with a password, must be saved in the new format first. Pictures inside Office files are not read. Macros are never run.

## What it does

- **Finds the data:** supplier, invoice number, dates, net, VAT, total, line items, bank transactions, and with AI a summary and the other details of any document.
- **Shows what is missing (with AI):** the AI lists what a document of this kind usually contains. What it found comes with the page, checked by the program. The rest is marked “Not found”. If the AI could not read the whole document, nothing is called missing.
- **Finds where something stands:** ask all documents at once for a word, a name or a topic. The question and the documents can be in different languages. The answer names the document and page of each passage, and one click opens the page. For short requests, the program also looks for the exact words in every page itself.
- **The conversation goes on:** ask again, ask about “page 1”, or click a suggested question. The AI knows the last six questions and answers. Each answer has its own Save, Copy and Delete.
- **Checks instead of guessing:** sums, VAT, dates, duplicates, scan quality. A value that the AI gives but that is not on the page goes to review.
- **Conversation (with AI):** ask in any language. Answers come with file, page and quote. The program checks that the quote is really there, and adds amounts and counts dates itself. A second AI model compares the answer with the documents. If they do not agree, the AI answers again, or the answer gets a note. If the AI cannot answer, or is off, it shows the best matching passages.
- **Explanations and advice (with AI):** ask why, ask for an opinion or a solution, disagree, or press “Explain more” under an answer. What the AI adds itself stands in a separate box, “Explained by the AI, not from your documents”.
- **Scans in other scripts (with AI):** Tesseract reads German and English here. Pages in other languages, such as Urdu, Hindi, French or Russian, are written down by the AI and marked, so that you compare important values.
- **References (optional):** press “References” under an answer to get background from Wikipedia, with links and checked quotes. If the answer is not in the documents, the program can look there by itself. It is off until the owner enters a contact in `.env`, because Wikipedia asks for one. This is general information and may not fit your case.
- **Voice in more than 40 languages:** English comes first, then Urdu, Hindi, Arabic, Chinese, Spanish and others. The browser (Chrome, Edge or Safari) writes your words while you speak. With “Any language (automatic)”, the AI recognises the language and writes the words after you press Stop. If the browser has no speech service, the program records instead. Browsers inside other apps often block the microphone, so use Chrome or Edge. No question is asked before you press Send. Tested with recorded English speech. Other languages depend on the browser or on Gemini.
- **Tables:** totals, averages and ranges of Excel and CSV columns are calculated by the program, not by the AI.
- **Works on phone, tablet and laptop**, in light and dark.
- **Save the results:** a finished report as Word or PDF, also in Urdu and Hindi, or the data as Excel, CSV or JSON with your own column layout. The conversation can be saved as Word, PDF or text.
- **Nothing stays:** see below.

## Private workspaces

- Each opened page has its own workspace with a secret name. Another page or visitor cannot see it.
- Closing or refreshing the page deletes everything at once. If documents are open, the browser asks first.
- If the browser crashes or a phone stops the page, it is deleted after 15 minutes. A page that nobody uses is emptied after 60 minutes.
- Results are kept in memory, and the files in a temporary folder that is emptied at every start and stop of the program.
- “Delete everything” does it at once. So save what you need.

![A scanned invoice. One amount could not be proven on the page, so the program asks for a check](docs/review.png)

![All documents of one workspace](docs/documents.png)

![Save as Word, PDF or Excel](docs/save.png)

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
- **AI on:** document text, and pictures of scanned pages, go to Google Gemini. With a free key, Google may use the content to improve its products and people may read it, so use invented or public documents only. With a paid key, Google says that it does not. Use client documents only if the client agrees. See [Google's terms](https://ai.google.dev/gemini-api/terms).
- **Microphone:** the browser turns speech into text. Chrome and Edge send the sound to Google or Microsoft for this. With “Any language”, the recording goes to Google Gemini. The program itself stores no sound.
- The key is stored only in `.env`, which Git ignores. Original files are never changed.
- Documents and results are deleted as described under “Private workspaces”. The program cannot delete what Google received through the AI.
- **Wikipedia, if switched on:** only general search words and your contact are sent. The AI is told to leave out private details, and the program blocks numbers, links and email addresses.
- On your own computer the server answers only there. Requests from other websites are refused.

## Online, for visitors

Set `APP_HOST` (for example `docs.example.com`) and run `python -m docassistant.web` behind HTTPS, as one process. Set `APP_PASSWORD` (at least 12 characters) only if visitors should sign in. The server needs Tesseract, and on Linux the Noto fonts (`fonts-noto-core`) for the PDF report.

Use a paid Gemini key for a public site and set `GEMINI_KEY_IS_PAID=yes`. Google's terms require one if people in the EU, Switzerland or the United Kingdom can use the site. Until then the start page tells visitors that the key is free and what that means.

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
| `docassistant/` | reading, OCR, extraction, checks, search, conversation, speech, export and reports |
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
| **Two Gemini models** | The first writes the answer, the second compares it with the documents. If one is busy, the other takes over, so nobody waits long. |
| **Checked quotes and Python Decimal** | A quote is shown only if it really stands in the file. Python adds the amounts exactly, because a language model can miscalculate. |
| **Memory instead of a database** | Documents are private. Each opened page has its own workspace, and nothing needs to stay after it is closed. |
| **python-docx and fpdf2** | They write the Word and PDF reports on the computer itself, so no document goes to a conversion service. |
| **HTML, CSS and JavaScript** | A small interface without a framework loads quickly and works on phone, tablet and laptop. |

## Limits

Handwriting is not reliable. A page with several columns is read column by column only if it holds running text. Without AI, only invoices and bank statements with common labels are turned into fields. "Accepted" means that all checks passed, not that a mistake is impossible.
