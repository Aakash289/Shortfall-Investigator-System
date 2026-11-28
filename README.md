# AI Google Review Bot

A simple tool that helps shop customers leave a Google review in under 30 seconds. The customer scans a QR code on a counter standee, taps a star rating, picks a few words about their visit, and AI writes a short review for them. They can edit it, then one tap copies it and opens the shop's Google review page, where they paste it and post.

One running app can serve many businesses at once. Each business has its own settings file, its own review page and its own QR code.

This guide covers everything: how it works, the tools behind it, how to set it up on your laptop, how to put it on GitHub, how to get an OpenAI key, how to put it online with Render, and how to add a new business.


## Contents

1. How it works for one business
2. How it works for many businesses
3. Tools used
4. The AI model
5. Architecture
6. Costs
7. Setup on your laptop (from the zip file)
8. Create your OpenAI API key
9. Put the code on GitHub
10. Put the app online with Render
11. Add a new business (the template)
12. Updating the app later
13. Troubleshooting
14. Common questions
15. Google's review rules


## 1. How it works for one business

Here is what a customer sees, step by step.

1. The customer scans the QR code on the standee (or taps the NFC sticker).
2. Their phone opens the shop's review page, for example `https://your-app.onrender.com/r/chai-corner`.
3. They tap a star rating from 1 to 5.
4. They pick a few options that describe their visit, such as "Great chai" or "Quick service". Happy customers see good points first. Unhappy customers see problems first. Anyone can tap "Show more options" to see everything.
5. They can add a few words of their own and choose a language (English, Hinglish, Hindi or Marathi).
6. They tap "Write my review". The app sends their choices to OpenAI, which writes a short, natural review in 2 to 4 sentences.
7. They can edit the text, or tap "Try another" for a different version.
8. They tap "Copy review". The review is copied, and the page shows three numbered steps for posting it on Google.
9. They tap "Open Google reviews". The shop's Google review page opens, where they tap the stars, paste the review (long press, then Paste), and tap Post. If pasting does not work, "Copy again" copies it once more.

The app never posts anything by itself. Google does not allow websites to post reviews for people, and browsers do not let one website type into another website's text box. So the review cannot be pasted into Google automatically. The customer pastes it and posts it themselves, which takes about 5 seconds.


## 2. How it works for many businesses

All businesses run inside the same app. Each business is a single settings file inside the `businesses` folder.

| File | Review page | Printable standee |
|---|---|---|
| `businesses/chai-corner.yaml` | `/r/chai-corner` | `/standee/chai-corner` |
| `businesses/style-street.yaml` | `/r/style-street` | `/standee/style-street` |
| `businesses/sharma-sweets.yaml` | `/r/sharma-sweets` | `/standee/sharma-sweets` |

The file name becomes the shop's link. Adding a new shop means adding one new file and pushing it to GitHub. Render then updates the live app on its own within a couple of minutes.

Each shop gets its own name, questions, options, languages and Google link. A cafe can show "Great chai" and "Tasty food" while a clothing shop shows "Perfect fitting" and "Good fabric quality", all from the same app.

Because all shops share one app, they also share one hosting bill. Ten shops on one $7 Render plan cost the same as one shop.


## 3. Tools used

| Tool | What it does here |
|---|---|
| Node.js | Runs the app |
| Express | The web server that serves the pages and handles requests |
| OpenAI API | Writes the review text |
| qrcode (npm package) | Creates the QR code image for each shop |
| js-yaml (npm package) | Reads the business settings files |
| dotenv (npm package) | Reads secret settings like the OpenAI key from the `.env` file on your laptop |
| HTML, CSS, JavaScript | The phone page the customer uses |
| GitHub | Stores the code online |
| Render | Hosts the app on the internet so phones can reach it |
| VS Code | Where you edit files and run commands |


## 4. The AI model

The app uses OpenAI's `gpt-4o-mini` model. It is fast, very cheap and more than good enough for short reviews.

The AI gets clear rules so the reviews sound like a real customer and stay honest:

1. Write 2 to 4 short sentences in first person, like someone typing on a phone.
2. Only mention the points the customer picked and their own note. Never invent details like staff names, dishes or prices.
3. Match the tone to the star rating. Low ratings stay honest and polite.
4. No hashtags, no emojis, no over the top marketing words.
5. Write in the language the customer picked.

The randomness setting is a little high on purpose, so two customers who pick the same options still get different wording.

To switch to another model later, change the `OPENAI_MODEL` setting in Render. No code changes are needed.


## 5. Architecture

### How the pieces connect

```
 Customer's phone
       |
       |  1. Scans QR code on the standee
       v
 +-------------------------------------------+
 |  Review Bot app (Node.js on Render)       |
 |                                           |
 |  /r/<shop>        review page             |
 |  /standee/<shop>  printable standee       |
 |  /qr/<shop>.png   QR code image           |
 |  /api/business    shop settings for page  |
 |  /api/generate    asks OpenAI for review  |
 |                                           |
 |  businesses/*.yaml  one file per shop     |
 +-------------------------------------------+
       |                          |
       | 2. Sends rating +        | 4. Customer taps
       |    chosen options        |    "Open Google reviews"
       v                          v
 +-------------+          +----------------------+
 | OpenAI API  |          | Google review page   |
 | writes the  |          | for that shop        |
 | review (3)  |          | customer pastes and  |
 +-------------+          | posts (5)            |
                          +----------------------+
```

### Folder structure

```
review-bot/
  server.js             The backend: pages, QR codes, OpenAI call
  public/
    review.html         The page customers see on their phone
  businesses/
    _TEMPLATE.yaml      Template to copy for a new shop (ignored by the app)
    chai-corner.yaml    Example: a cafe
    style-street.yaml   Example: a clothing shop
  package.json          List of packages the app needs
  package-lock.json     Exact package versions
  .env.example          Example of the secret settings file
  .env                  Your real secret settings (you create this, never upload it)
  .gitignore            Tells Git which files never to upload
  README.md             This guide
```

### Safety built in

1. The OpenAI key stays on the server. Customers never see it.
2. The app only accepts options that exist in that shop's file, so nobody can trick the AI with their own instructions.
3. Each phone can generate at most 10 reviews every 10 minutes, so nobody can spam it and use up your OpenAI credit.
4. If a shop file has a formatting mistake, the app skips that file and prints which line is wrong. The other shops keep working.


## 6. Costs

All rupee figures use roughly ₹95 to the US dollar (November 2026). Prices and exchange rates change, so check render.com/pricing and OpenAI's pricing page before quoting anyone.

### The three things you pay for

**Hosting (Render).** Render charges per running app, not per shop and not per review. One app serves every shop.

| Render plan | Monthly cost | What it is like |
|---|---|---|
| Hobby workspace | $0 | The account itself. You need nothing more for this project. |
| Free instance | $0 | Good for testing. The app sleeps after 15 minutes with no visitors, and the next visit takes about a minute to load. |
| Starter instance | $7 (about ₹665) | Always awake. Recommended once real shops use it. Easily handles dozens of shops. |
| Standard instance | $25 (about ₹2,375) | Only needed if the app becomes very busy. Most people will never need it. |

**AI (OpenAI).** You pay only for what customers actually use. With `gpt-4o-mini` (about $0.15 per million input tokens and $0.60 per million output tokens), one review uses roughly 250 tokens in and 80 tokens out.

| Usage | Approximate cost |
|---|---|
| 1 review | about $0.0001 (less than 1 paisa) |
| 1 review where the customer taps "Try another" twice | about 3 paisa |
| 1,000 reviews | about $0.10 (₹10) |
| 10,000 reviews | about $1 (₹95) |
| 50,000 reviews | about $5 (₹475) |

OpenAI works on prepaid credit. Adding $5 to start lasts a very long time for this app.

**Physical items (one time, per shop).** These are rough local market prices. Check with a printer near you.

| Item | Rough cost |
|---|---|
| Laminated printed QR card | ₹30 to ₹100 |
| Acrylic table standee with print | ₹150 to ₹400 |
| NFC sticker for tap-to-review (optional) | ₹30 to ₹60 |

**Optional:** a custom web address such as `reviewbot.in` costs roughly ₹700 to ₹1,200 a year, shared by all shops. It looks more professional but is not needed.

### Cost per shop as you grow

Hosting is one shared bill, so each shop gets cheaper as you add more. This table assumes the Starter plan and a typical local shop with about 20 scans a day (around 600 reviews a month).

| Number of shops | Render per month | OpenAI per month | Total per month | Monthly cost per shop |
|---|---|---|---|---|
| 1 | ₹665 | about ₹6 | about ₹670 | about ₹670 |
| 5 | ₹665 | about ₹30 | about ₹695 | about ₹140 |
| 10 | ₹665 | about ₹60 | about ₹725 | about ₹73 |
| 25 | ₹665 | about ₹150 | about ₹815 | about ₹33 |

Add the one time standee cost of roughly ₹200 to ₹450 for each new shop.

### How many reviews one $7 plan can handle

There is no review limit on the plan. Each review is a small, quick job, and most of the time is spent waiting for OpenAI's answer. A rough estimate is several thousand reviews a day, which is far more than 10 or even 50 local shops will produce. In practice, the only cost that grows with usage is OpenAI.

The app also limits each phone to 10 reviews every 10 minutes, so nobody can spam it and burn through the OpenAI credit.

### Pricing idea for selling to shops

The reel that inspired this project sold an AI review standee for ₹399. A simple model that covers costs from the second or third shop onwards is a one time setup fee (for example ₹399 to ₹999, which covers the standee) plus a small monthly fee (for example ₹99 to ₹199 per shop).


## 7. Setup on your laptop (from the zip file)

These steps are for Windows. All commands go into the VS Code terminal.

### What to install first

1. **VS Code**: download from code.visualstudio.com and install.
2. **Node.js**: download the **LTS** version from nodejs.org and install with the default options.
3. **Git**: download from git-scm.com and install with the default options.

After installing, close and reopen VS Code so it sees the new tools.

### Unzip and open the project

1. Unzip `google-review-bot.zip` into a folder, for example `C:\Users\YourName\Documents\projects`. You will get a folder called `review-bot`.
2. In VS Code, click **File > Open Folder** and pick the `review-bot` folder itself (the one with `server.js` directly inside it).
3. Open the terminal with **Terminal > New Terminal**.

Before running any command, check that the terminal line ends with `review-bot>`. If it does not, run `cd review-bot` first.

### Check the tools are installed

```
node -v
npm -v
git --version
```

Each one should print a version number. If you see "not recognized", restart VS Code. If that does not help, restart the computer.

### Install the packages

```
npm install
```

This downloads everything the app needs into a `node_modules` folder.

### Create your secret settings file

```
Copy-Item .env.example .env
```

Open `.env` in VS Code. For now it can stay like this:

```
OPENAI_API_KEY=sk-your-key-here
OPENAI_MODEL=gpt-4o-mini
PORT=3000
```

Without a real key, the app still runs and writes simple template reviews, which is fine for a first test. Section 8 shows how to get a real key.

### Run the app

```
npm start
```

You should see:

```
Loaded 2 business(es): chai-corner, style-street
Review bot running on port 3000 (QR codes use the address the page is opened from)
```

Two warnings about missing Google links are normal for the example shops.

Open `http://localhost:3000` in your browser and click a review page to try it. To stop the app, click in the terminal and press **Ctrl + C**.


## 8. Create your OpenAI API key

1. Go to **platform.openai.com** and sign up or log in.
2. Open **Settings > Billing** and add a small amount of prepaid credit. $5 lasts a very long time for this app. Turning on a usage alert or auto recharge here is a good idea, so reviews never stop because the credit ran out.
3. Open **API keys** and click **Create new secret key**. Give it a name like "review bot".
4. Copy the key straight away. OpenAI shows it only once. It starts with `sk-`.
5. Open `.env` in VS Code and paste it after `OPENAI_API_KEY=`, for example `OPENAI_API_KEY=sk-proj-abc123...`, then save.
6. Restart the app (Ctrl + C, then `npm start`). The line "No OPENAI_API_KEY set" should be gone, and reviews will now be written by AI.

Keep the key secret. Never put it in `.env.example`, never paste it in chat, and never share a screenshot of the `.env` file. If a key is ever exposed, delete it on the API keys page and create a new one.


## 9. Put the code on GitHub

### Create an empty repository

1. Go to **github.com/new**.
2. Give it a name, for example `Google-Review-Bot`.
3. Choose Private or Public. Private is fine, since Render can still read it.
4. Leave "Add a README", ".gitignore" and "license" all unticked. The repository must start empty.
5. Click **Create repository** and copy its URL from the page. It looks like `https://github.com/YourUsername/Google-Review-Bot.git`.

### Upload the code

Run these one at a time in the VS Code terminal:

```
git init
git add .
git status
```

Check the list that `git status` prints. It must **not** include `.env` or `node_modules`. The `.gitignore` file keeps them out. If either one appears, stop and check that `.gitignore` is in the `review-bot` folder.

If the list looks right:

```
git commit -m "First version of review bot"
git branch -M main
git remote add origin https://github.com/YourUsername/Google-Review-Bot.git
git push -u origin main
```

Replace the URL with your own repository URL. A window may ask you to sign in to GitHub the first time.

Refresh the repository page on GitHub. You should see the files, with no `.env` and no `node_modules`.

### If the push is blocked with "Push cannot contain secrets"

This means a real OpenAI key ended up in a file being uploaded, usually `.env.example`. Do **not** click the "allow the secret" link. Instead:

1. Put the placeholder back in `.env.example` (`OPENAI_API_KEY=sk-your-key-here`) and save. Your real key belongs only in `.env`.
2. Wipe the local history and start again:

```
Remove-Item -Recurse -Force .git
git init
git add .
git status
git commit -m "First version of review bot"
git branch -M main
git remote add origin https://github.com/YourUsername/Google-Review-Bot.git
git push -u origin main
```


## 10. Put the app online with Render

Render runs the app on the internet so customers' phones can open it.

### Create the account

1. Go to **render.com** and sign up with **GitHub**.
2. Allow Render to access your GitHub when asked.

### Create the web service

1. Click **+ New** and choose **Web Service**. Do not choose Static Site, because a static site cannot run the server or call OpenAI.
2. Under Source Code, choose **GitHub** and pick your repository. If it is not listed, click **Configure account**, choose **Only select repositories**, pick your repository, and save.
3. Click **Connect**.

### Fill in the settings

| Setting | Value |
|---|---|
| Name | `google-review-bot` (becomes part of the web address) |
| Language | Node |
| Branch | `main` |
| Region | Singapore (closest to India) |
| Root Directory | leave empty |
| Build Command | `npm install` |
| Start Command | `npm start` |
| Instance Type | Free for testing, Starter for real shops |

If Render fills in the Build Command with something else, replace it with just `npm install`.

### Add the environment variables

Scroll to **Environment Variables** and add:

| Key | Value |
|---|---|
| `OPENAI_API_KEY` | your OpenAI key |
| `OPENAI_MODEL` | `gpt-4o-mini` |

Do not add `PORT`. Render sets it itself.

### Deploy

1. Click **Deploy Web Service** and wait 2 to 4 minutes.
2. When it works, the log shows `Loaded 2 business(es)` and the page shows a green **Live** label.
3. Copy your web address from the top of the page, for example `https://google-review-bot-abcd.onrender.com`.

### About BASE_URL (optional)

You do not need to set anything for the QR codes. The app builds each QR code from the address the standee page was opened on. Open the standee from your Render address and the QR code points to your Render address.

Only add a `BASE_URL` environment variable if you later use a custom domain (for example `https://reviews.yourshop.in`) and want every QR code to use it. Put the full address with no slash at the end.

Always print standees from the live Render address, never from `http://localhost:3000`. A standee opened on localhost has a QR code that points to your laptop, which phones cannot open.

### Test on your phone

1. Open `https://your-address/standee/chai-corner` on your laptop.
2. Scan the QR code with your phone. The review page should open.
3. Pick stars and options and tap "Write my review". You should get an AI written review.

### Upgrading the plan later

Go to **Settings > Instance Type**, pick the new plan and confirm. The web address, settings and printed QR codes all stay the same. Do it at a quiet time, since the app restarts for a minute or two.

Moving to a new Render account or creating a new service **does** change the web address, which breaks printed QR codes. Decide whose account the app lives in before printing any standees.


## 11. Add a new business (the template)

### Step 1: Copy the template

1. In VS Code, open the `businesses` folder.
2. Right click `_TEMPLATE.yaml`, choose Copy, then right click the `businesses` folder and choose Paste.
3. Rename the copy to the shop's short name, using only small letters, numbers and dashes. Example: `sharma-sweets.yaml`. This becomes the shop's link: `/r/sharma-sweets`.

The file name rule matters. Use only small letters, numbers and dashes. No capital letters, no spaces and no underscores.

| File name | Works? | Why |
|---|---|---|
| `shubh-gajra.yaml` | Yes | Small letters and dashes only |
| `sharma-sweets-2.yaml` | Yes | Numbers are fine |
| `Shubh_Gajra_Shop.yaml` | No | Has capital letters and underscores |
| `shubh gajra.yaml` | No | Has a space |

If the name breaks the rule, the app skips the file and the shop's page shows "Business not found". To fix it, rename the file in VS Code (right click, Rename), then push with `git add -A`, `git commit` and `git push`. Git picks up the rename by itself.

The shop's links always match the file name without `.yaml`. For `shubh-gajra.yaml` the links are `/r/shubh-gajra` and `/standee/shubh-gajra`.

The template itself is ignored by the app because its name starts with an underscore.

### Step 2: Fill in the file

Change the text after each colon. Do not change the words before the colon, and keep the same spacing at the start of each line.

| Field | What to put | Example |
|---|---|---|
| `name` | Shop name, exactly as customers know it | `Sharma Sweets` |
| `category` | Type of shop and area. The AI uses this. | `sweet shop in Dadar, Mumbai` |
| `google_review_link` | The shop's Google review link (see Step 3) | `"https://g.page/r/CbX9aBcD/review"` |
| `place_id` | Only if there is no review link (see Step 3) | `"ChIJN1t_tDeuEmsRUsoyG83frY4"` |
| `page: title` | Big heading. Leave `""` to use the shop name. | `""` |
| `page: subtitle` | Small line under the heading | `Enjoyed your sweets? Tell others in 30 seconds.` |
| `page: rating_question` | Question above the stars | `How was your visit?` |
| `page: options_question` | Question above the options | `What did you like? Pick a few` |
| `page: note_question` | Question above the text box | `What did you buy? (optional)` |
| `page: note_placeholder` | Grey example text in the box | `e.g. kaju katli for Diwali` |
| `page: button_text` | Main button | `Write my review` |
| `page: standee_message` | Line printed on the standee | `Loved our sweets? Tell others on Google.` |
| `languages` | Languages to offer. The first is the default. | `English`, `Hinglish`, `Hindi`, `Marathi` |
| `good_points` | 6 to 10 short positive options, 1 to 4 words each | `Fresh sweets`, `Pure ghee taste`, `Neat packing` |
| `bad_points` | 4 to 6 honest problem options | `Too sweet`, `Long queue`, `Not fresh` |

A few rules that prevent mistakes:

1. Every item in a list starts with two spaces, a dash and a space, like `  - Fresh sweets`.
2. If a line has a colon (`:`) or a `#` inside the text, put the whole text in double quotes. Example: `subtitle: "Open: 9 to 9"`
3. Edit the file in VS Code or Notepad, not Word. Word changes quote marks and breaks the file.

The files `chai-corner.yaml` (a cafe) and `style-street.yaml` (a clothing shop) are complete examples. Copy whichever is closest to the new shop.

### Step 3: Get the shop's Google link

The "Open Google reviews" button needs to know which shop to open on Google. Fill in **one** of these two.

**Option A: Google review link (best, needs the shop owner)**

1. The owner signs in to the Google account that manages the shop.
2. They search the shop's name on Google, or open business.google.com.
3. They click **Ask for reviews** (sometimes "Get more reviews" or "Share review form") and copy the link.
4. It looks like `https://g.page/r/CbX9aBcDeFgH12EAE/review`. Put it in `google_review_link` inside double quotes.

**Option B: Place ID (anyone can find it)**

1. Search for **Google Place ID Finder** and open the page on developers.google.com.
2. Type the shop's name and area into the map's search box and pick the right shop.
3. Copy the Place ID shown on the map. It starts with `ChIJ`.
4. Put it in `place_id` inside double quotes, and leave `google_review_link` as `""`.

**Check the link before using it.** Paste the review link into a browser, or for a Place ID open `https://search.google.com/local/writereview?placeid=YOUR_PLACE_ID`. The correct shop's review box should open. Close it without posting.

### Step 4: Test it on your laptop

```
npm start
```

The terminal should list the new shop in "Loaded ... business(es)". If it says "Skipping sharma-sweets.yaml", read the message. It names the line with the mistake. Fix it, then press Ctrl + C and run `npm start` again.

Open `http://localhost:3000/r/sharma-sweets` and try the full flow, including the Google button.

### Step 5: Publish it

Press Ctrl + C to stop the app, then:

```
git add -A
git commit -m "Add Sharma Sweets"
git push
```

Render updates the live app within a couple of minutes.

### Step 6: Print the standee

1. Open `https://your-address/standee/sharma-sweets`.
2. Scan the QR code with your phone and run through the whole flow once more on the live site.
3. Print the page (Ctrl + P), or download just the QR image from `https://your-address/qr/sharma-sweets.png` and send it to a printer for a proper acrylic standee.
4. For NFC, write the link `https://your-address/r/sharma-sweets` onto an NTAG213 sticker using the free **NFC Tools** app on your phone.

Once printed, the QR code never needs to change. To change the shop's options later, edit its file and push again. The same standee keeps working.


## 12. Updating the app later

Every change follows the same three commands:

```
git add -A
git commit -m "Describe what you changed"
git push
```

Render redeploys on its own after each push. There is nothing to click on Render.

| Task | What to do |
|---|---|
| Add a shop | Add a new file in `businesses`, then push |
| Change a shop's options or text | Edit its file, then push |
| Remove a shop | Delete its file, then push. Its page and QR code stop working. |
| Change the AI model | Change `OPENAI_MODEL` in Render's Environment settings |
| Change the OpenAI key | Change `OPENAI_API_KEY` in Render, and in `.env` on your laptop |


## 13. Troubleshooting

| Problem | Fix |
|---|---|
| `npm` says "Could not read package.json" | The terminal is in the wrong folder. Run `cd review-bot`. |
| "Cannot find module" when starting | Run `npm install` inside the `review-bot` folder. |
| "Port 3000 already in use" | The app is already running in another terminal. Press Ctrl + C there. |
| App says "Loaded 0 business(es)" | The `businesses` folder is missing or in the wrong place. It must sit next to `server.js`. |
| "Skipping something.yaml" | That file has a mistake. The message names the line. Check spacing, dashes and quotes. |
| Page says "Business not found" | The link does not match a shop file, or the file was skipped. Check that the part after `/r/` or `/standee/` is exactly the file name without `.yaml`, that the file name uses only small letters, numbers and dashes, and that Render has finished redeploying after your push. |
| `git mv` says "bad source" | The file was already renamed in VS Code. Skip `git mv` and just run `git add -A`, then commit and push. |
| Google shows a 404 error | The shop has no real `google_review_link` or `place_id` yet, or it was copied wrong. |
| QR code opens localhost or nothing on the phone | The standee was opened on `localhost`. Open it from your live Render address instead, press Ctrl + F5 to refresh, and scan again. |
| Reviews say "Could not write the review right now" | OpenAI credit has run out, or the key is wrong. Check Billing and API keys on platform.openai.com, and check the Render logs. |
| Page takes a minute to load | The free Render plan was asleep. Upgrade to Starter for real shops. |
| Git says "remote origin already exists" | Run `git remote set-url origin YOUR_REPO_URL` |
| Git says "Author identity unknown" | Run `git config --global user.name "Your Name"` and `git config --global user.email "your@email.com"`, then commit again. |
| Push blocked: "Push cannot contain secrets" | See the end of section 9. |


## 14. Common questions

**Can the review be pasted into Google automatically?**
No. Google's review link only opens an empty review box, and there is no way to send text into it. Browsers also block one website from typing into another website's text box, for security. That is why every product like this, including paid ones, asks the customer to paste. The app makes this as easy as possible: it copies the review, shows three numbered steps (tap the stars, long press and Paste, tap Post), and opens Google only when the customer taps "Open Google reviews".

**Can I test the Google button without posting a review?**
Yes. Go through the flow, tap "Open Google reviews", check that the right shop's review box opens, then close it without posting. Do not post test reviews. Reviews from the owner, staff or someone who is not a real customer break Google's rules and can be removed.

**Do I need a separate app or Render plan for each shop?**
No. One app and one Render plan serve every shop. Each shop is just one file in the `businesses` folder.

**Will printed QR codes stop working if I change a shop's options?**
No. The QR code only holds the shop's link. Edit the shop's file and push as often as you like. The QR code changes only if the file name, the Render web address or the Render account changes.

**Can I see which shop got how many reviews?**
Not yet. The app does not store anything. Tracking scans per shop could be added later.

## 15. Google's review rules

Google removes reviews, and can penalise a shop's listing, if review rules are broken. The app is built to stay within them, and it should stay that way.

1. **No review gating.** Every customer, happy or unhappy, must be able to post on Google. Never hide the Google button for low ratings.
2. **No rewards for reviews.** Shops must not offer discounts, freebies or anything else in exchange for a review.
3. **Real customers only.** Staff and owners should not post reviews for their own shop.
4. **The customer stays in control.** The AI only writes about what the customer picked, and the customer can edit everything before posting.

Explain these rules to every shop owner before giving them a standee.
