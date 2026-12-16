# Live Testing Checkpoints

- **Website:** http://127.0.0.1:5000
- **Admin panel:** http://127.0.0.1:5000/admin/login
- **Admin login:** `admin` / `KofdomAdmin#2026` (change it under **Admin → Password** when finished testing)

Tick each box as you go. Every checkpoint includes what you should see.

---

## 1. Public website loads

- [ ] **Home** (`/`) — hero says "Changing Lives. Building Communities.", nav has Home, About, Projects, Events, Volunteer, Donate, Contact.
- [ ] **Impact stats** — "Confirmed Donations" shows **GHS 0.00** (the existing GHS 5,000 donation is still Pending). "Beneficiaries Reached" shows **155**, "Volunteers" shows **2**.
- [ ] **Footer** — email `juliusowusuofori@gmail.com`, phone `+233 59 537 8657`, and Quick Links are clickable links to the pages.
- [ ] **About** (`/about`) — mission, vision and values render.
- [ ] **Projects** (`/projects`) — Education Support Program (GHS 20,000.00 target) and Community Health Outreach (GHS 15,000.00 target) appear with progress bars and "Donate to this project" buttons.
- [ ] **Events** (`/events`) — shows "No upcoming events." (no events added yet).
- [ ] **Favicon/tab icon** — small purple K icon appears in the browser tab.

## 2. Donate flow (main new feature)

- [ ] Open **Donate** (`/donate`). You see "How to complete your donation" with Mobile Money number `0595378657` / KOFDOM Foundation, then the pledge form.
- [ ] Click **Donate to this project** on a project card; the Donate page opens with that project already selected in "Allocate to a Project".
- [ ] Try submitting with an empty name or amount — browser blocks it (required fields).
- [ ] Submit a valid pledge, e.g. Name `Test Donor`, Amount `100`, Email `test@example.com`, allocate to Education Support Program. **Expected:** redirect to a receipt panel showing a reference like `KFD-20261216-XXXX`, status "Pending", and a flash message "Donation recorded successfully."
- [ ] Note the reference number.
- [ ] **Home** now still shows GHS 0.00 confirmed (new pledge is Pending, so it must not count yet).
- [ ] **Admin → Donations** — the new GHS 100.00 pledge appears at the top with status Pending, project "Education Support Program", and Confirm / Reject / Delete buttons.
- [ ] Click **Confirm** on the GHS 100.00 pledge. **Expected:** status becomes Confirmed.
- [ ] **Home** now shows **GHS 100.00** confirmed donations.
- [ ] **Projects** — Education Support Program now shows **GHS 100.00** raised (its progress bar moves slightly).
- [ ] Back in **Admin → Donations**, click **Reject** on another pending pledge. **Expected:** status Rejected and it never counts toward the project or homepage totals.
- [ ] Click **Delete** on a test pledge. **Expected:** browser asks for confirmation, then the row disappears.
- [ ] **Search/filter** — type part of a donor name or reference in the Donations search box, or filter by status; only matching rows show. Use **Clear** to reset.
- [ ] **Export CSV** — clicking Export CSV downloads `kofdom-donations.csv` containing the donations table.

## 2b. Paystack online payments — local testing (no domain needed)

No hosted domain is required. Local callback is `http://127.0.0.1:5000/payments/paystack/callback` (already configured in `.env`).

1. Paste your Paystack **test** keys into the git-ignored `.env` file (`PAYSTACK_SECRET_KEY=sk_test_...`, `PAYSTACK_PUBLIC_KEY=pk_test_...`).
2. Restart the server:

```bash
kill $(cat server.pid) 2>/dev/null || true
python3 app.py > server.log 2>&1 & echo $! > server.pid
```

3. The Paystack option appears on `/donate` after restart.

- [ ] **Without keys** the Donate page shows Mobile Money/Bank instructions and no "Paystack" option; posting `payment_method=Paystack` manually is rejected with "Online payment is not available right now".
- [ ] **With test keys** the Donate page adds "Pay Online with Paystack" and the payment method **Paystack (card / mobile money online)**.
- [ ] The Paystack secret key never appears in page source or network responses — only the server talks to Paystack.
- [ ] Submit a pledge with Payment Method **Paystack**, e.g. Amount `100`, Email `test@example.com` (email is required for online payments), optionally linked to a project. **Expected:** browser redirects to `https://checkout.paystack.com/...` showing the GHS 100.00 amount and your email.
- [ ] If checkout does not open (e.g. bad test key), the pledge is still saved as Pending and the receipt shows the error plus manual Mobile Money/bank instructions and a **Pay now with Paystack** retry button.
- [ ] While the pledge is Pending, **Home** and the linked **Projects** total do **not** include it yet; **Admin → Donations** shows it Pending with `Paystack: initialized`.
- [ ] Complete payment using a Paystack **test card / test Mobile Money** from the Paystack dashboard docs. **Expected:** browser returns to `http://127.0.0.1:5000/payments/paystack/callback?reference=...`, then the receipt page shows **Confirmed**, "Your online payment is confirmed", and "Payment received".
- [ ] The donation now appears as **Confirmed** in **Admin → Donations** with `Paystack: success`, and **Home** + the linked **Projects** progress bar both increase by the donation amount.
- [ ] **Paystack dashboard → Transactions** shows the transaction with the same reference (`KFD-...`) and status success.
- [ ] **Reports** now includes a **By Payment Method** table showing Paystack confirmed totals; **Export Donations CSV** includes `paystack_reference`, `paystack_status`, `paystack_paid_at`, `gateway_response` with values for this donation.
- [ ] **Failed/abandoned payment:** start another Paystack pledge and cancel/decline on the Paystack page (or close the tab). **Expected:** donation stays Pending; returning to the receipt shows a warning, manual Mobile Money/bank instructions and a **Pay now with Paystack** button.
- [ ] Click **Pay now with Paystack** on a Pending Paystack receipt — **Expected:** a fresh Paystack checkout opens and, after paying, the donation confirms. (A retry uses a new Paystack reference like `KFD-...-A1B2` while the donation keeps its original reference.)
- [ ] **Webhook check (optional locally):** Paystack cannot reach `127.0.0.1` directly, so the browser callback above is what confirms payments locally. The webhook is a backup for abandoned browsers; to test it locally use a tunnel (e.g. `ngrok http 5000`), set `PAYSTACK_CALLBACK_URL` and the Paystack dashboard webhook URL to `https://<tunnel-host>/...`, then pay with a test card. Expected: donation confirms via webhook and `server.log` shows `Paystack webhook charge.success ... -> confirmed`; repeated delivery does not double-confirm or send duplicate emails. In production, set the webhook URL to `https://your-domain/payments/paystack/webhook`.
- [ ] **Webhook security:** a POST to `/payments/paystack/webhook` without a valid `x-paystack-signature` returns **401** and changes nothing (automated tests cover this; a valid tunnel/dashboard delivery confirms authenticity).
- [ ] **Already-confirmed retry:** opening the old receipt or POSTing to `/donate/pay` for a confirmed donation shows "already been paid and confirmed" and does not start a new payment.
- [ ] **Restart/migration:** restarting keeps the existing database and records, including the original GHS 5,000 pending pledge, projects and volunteers; Paystack columns remain present.

## 3. Volunteer sign-up

- [ ] On `/volunteer`, submit the form with Name `Test Volunteer`, Email `volunteer@example.com`, Availability `Weekends`.
- [ ] **Expected:** flash "Thank you for volunteering with KOFDOM Foundation!" and the homepage "Volunteers" count goes from 2 to **3**.
- [ ] Submit the same email again (any name) — **Expected:** "You are already registered as a volunteer." and the count stays at 3.
- [ ] Enter an invalid email like `not-an-email` — validation error appears and nothing is saved.

## 4. Contact form & inbox

- [ ] On `/contact`, submit Name `Test Sender`, Email `sender@example.com`, Subject `Testing`, Message `Hello there`. **Expected:** "Thank you for your message. We will get back to you shortly."
- [ ] In **Admin → Messages**, the message appears with a "New" badge.
- [ ] Click **Mark Handled** — badge changes to "Handled". Toggle back to "Mark Unread" if you like.
- [ ] The **Dashboard** shows the unread-message count.
- [ ] Delete the test message — it disappears.

## 5. Admin panel

- [ ] Open `/admin` while logged out — redirected to `/admin/login` with "Please log in as administrator."
- [ ] Login page shows no demo credentials/hint.
- [ ] Log in with `admin` / `KofdomAdmin#2026`. **Expected:** dashboard with stat cards (Confirmed GHS 0.00, Pending GHS 5,000.00 initially, Unread Messages, Beneficiary Records, Beneficiaries Reached 155, Volunteers, Projects 2, Events 0) and Recent Donations table showing **OWUSU JULIUS OFORI — GHS 5,000.00 — Pending**.
- [ ] Logout link is present on **every** admin page; clicking it logs you out and returns to Home.

## 6. Admin CRUD checkpoints

### Projects
- [ ] **Admin → Projects → Add Project** with target `abc` or beneficiaries `abc` — rejected with an error message, **no 500 error page**, project list unchanged.
- [ ] Add a project: Name `Clean Water`, Target `5000`, Offline Funds `250`, Beneficiaries `40`, Status `Active`. **Expected:** appears in the table and on the public `/projects` page as GHS 5,000.00 target with **GHS 250.00** raised.
- [ ] Click **Edit** on Clean Water, change name to `Clean Water Phase 2` and status to `Completed`, Save. Public project page updates.
- [ ] Delete a project that has a linked donation — the donation remains in Donations and shows "General Fund" as its project (not deleted).

### Beneficiaries
- [ ] **Admin → Beneficiaries** — add `Test Beneficiary` (Location `Accra`, Category `Student`, Assistance `Books`). Appears in table; Dashboard "Beneficiary Records" increases by 1.
- [ ] Edit the record, save, see the updated values. Delete it, confirm the dialog, record disappears.

### Events
- [ ] **Admin → Events** — try adding an event with no date or an impossible date; rejected, nothing saved.
- [ ] Add a future event (e.g. next month, title `Community Day`, location `Accra`) and a past event (last month, title `Past Drive`).
- [ ] Public **Events** page: future event appears under **Upcoming Events**, past event appears under **Past Events** (never mixed).
- [ ] Edit an event title/date, then delete the test event.

### Volunteers
- [ ] **Admin → Volunteers** — search by `volunteer@example.com`; only the test volunteer shows. Edit then delete the test volunteer.

## 7. Reports & exports

- [ ] **Admin → Reports** — shows totals by Status, by Month, by Purpose, by Payment Method, and by Project. After confirming a test donation, its amount appears under Confirmed and under the linked project/payment method.
- [ ] Click each **Export … CSV** button; a `.csv` file downloads and opens with a header row and records.

## 8. Security/UX quick checks

- [ ] In the admin panel, open browser DevTools → Network on any page: response headers include `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`.
- [ ] Resize the browser to phone width — public nav collapses to a **Menu** button that opens/closes the links.
- [ ] Press Tab from the top of a public page — a "Skip to content" link appears first.
- [ ] **Admin → Password** — change the password (min 8 characters, must confirm). Log out and log back in with the new password. (Do this if you want to keep using the app yourself.)
- [ ] Optional negative test: submit a form while the page is open in two tabs and log out in one; the stale form submit should show a "security token" error page rather than changing data.

## 9. Persistence check

- [ ] Refresh pages / restart the browser — your test data is still there.
- [ ] Restart check (optional): stop the server (`kill $(cat server.pid)`) and start it again with `python3 app.py`; the migrated database and all records are still present. Set `SECRET_KEY` before starting if you want to stay logged in across restarts.

## Notes / things to ignore during this pass

- The server is the Flask **development server** on localhost only — fine for this test, not for public hosting.
- Email sending is off (`MAIL_ENABLED=0`), so receipts/notifications are only logged, not delivered (including the Paystack confirmation email).
- Paystack is **off until `PAYSTACK_SECRET_KEY` is set**; then online card/Mobile Money checkout is enabled. Manual Mobile Money/bank/cash pledges still use the receipt instructions and admin confirmation.
- Test keys start with `sk_test_` and move no real money; never use live keys for testing and never commit keys to git.
- Automated suite status: `python3 -m unittest discover -s tests -v` — 148 tests, all passing (Paystack covered with mocked API/webhook tests in `tests/test_paystack.py`).
- Local `.env` is git-ignored and loaded automatically by `python3 app.py`; it is already set up with the local callback URL. Paystack stays off until `PAYSTACK_SECRET_KEY` is filled in.
- Login lockout: 5 wrong password attempts locks login for 15 minutes for that browser IP (restart the server to clear it during testing if needed).
