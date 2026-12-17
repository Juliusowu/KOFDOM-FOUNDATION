/** Public-facing routes. */

import crypto from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";
import express from "express";

import * as payments from "../payments.js";
import { sendEmail } from "../mail.js";
import { now, todayIso, fetchProjectsWithTotals } from "../db.js";
import { formatPesewas, parseAmountToPesewas } from "../money.js";
import {
  DONATION_PURPOSES,
  PAYMENT_METHODS,
  VOLUNTEER_AVAILABILITY,
  cleanText,
  isValidChoice,
  isValidEmail,
} from "../validation.js";
import { asyncHandler, only } from "./common.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT_DIR = path.resolve(__dirname, "..", "..");

export const REFERENCE_RE = /^KFD-\d{14}(-[0-9A-F]{4})?$/;
export const PAYSTACK_METHOD = payments.PAYSTACK_METHOD;

const META = {
  home: "KOFDOM Foundation creates opportunities, supports vulnerable people and builds stronger communities through education, health and community development.",
  about:
    "Learn about KOFDOM Foundation's mission, vision and values.",
  projects:
    "See the projects KOFDOM Foundation is running and how your donation makes an impact.",
  events:
    "Upcoming and past community events from KOFDOM Foundation.",
  donate:
    "Support KOFDOM Foundation's work in education, health and community development with a donation.",
  volunteer:
    "Join KOFDOM Foundation as a volunteer and use your time and skills to serve communities.",
  contact:
    "Get in touch with KOFDOM Foundation by email, phone or through our contact form.",
};

function paymentInstructionsText(config) {
  const lines = [
    "Mobile Money:",
    `  Number: ${config.momoNumber}`,
    `  Name: ${config.momoName}`,
  ];
  if (config.bankAccountNumber) {
    lines.push(
      "",
      "Bank Transfer:",
      `  Bank: ${config.bankName}`,
      `  Account Name: ${config.bankAccountName}`,
      `  Account Number: ${config.bankAccountNumber}`
    );
  }
  return lines.join("\n");
}

async function generateReference(db) {
  const stamp = () => {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return (
      `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}` +
      `${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`
    );
  };
  for (let i = 0; i < 20; i += 1) {
    const candidate = `KFD-${stamp()}-${crypto.randomBytes(2).toString("hex").toUpperCase()}`;
    const exists = await db.query(
      "SELECT 1 FROM donations WHERE reference = $1",
      [candidate]
    );
    if (exists.rowCount === 0) return candidate;
  }
  return `KFD-${stamp()}-${crypto.randomBytes(4).toString("hex").toUpperCase()}`;
}

function paystackEnabled(config) {
  return payments.isConfigured(config);
}

function paystackCallbackUrl(req, config) {
  const configured = cleanText(config.paystackCallbackUrl);
  if (configured) return configured;
  return `${req.protocol}://${req.get("host")}/payments/paystack/callback`;
}

function safeAuthorizationUrl(value) {
  const text = cleanText(value);
  if (!text) return null;
  try {
    const parsed = new URL(text);
    if (parsed.protocol !== "https:" || !parsed.host) return null;
    return text;
  } catch {
    return null;
  }
}

async function newPaystackReference(db, donation) {
  const base = donation.reference;
  if (!donation.paystack_reference) return base;
  for (let i = 0; i < 20; i += 1) {
    const candidate = `${base}-${crypto.randomBytes(2).toString("hex").toUpperCase()}`;
    const exists = await db.query(
      "SELECT 1 FROM donations WHERE paystack_reference = $1",
      [candidate]
    );
    if (exists.rowCount === 0) return candidate;
  }
  return `${base}-${crypto.randomBytes(4).toString("hex").toUpperCase()}`;
}

async function initializePaystack(ctx, req, donation) {
  const { config, db, logger } = ctx;
  const reference = await newPaystackReference(db, donation);
  let data;
  try {
    data = await payments.initializeTransaction(config, {
      email: donation.email,
      amountPesewas: donation.amount_pesewas,
      reference,
      callbackUrl: paystackCallbackUrl(req, config),
      metadata: {
        donation_reference: donation.reference,
        donor_name: donation.donor_name,
      },
    });
  } catch (error) {
    if (error instanceof payments.PaystackError) {
      await db.query(
        "UPDATE donations SET paystack_status = 'error' WHERE id = $1",
        [donation.id]
      );
      logger.warn(
        `Paystack initialize failed for ${donation.reference}: ${error.message}`
      );
      return { authorizationUrl: null, error: error.message };
    }
    throw error;
  }

  const authorizationUrl = safeAuthorizationUrl(data.authorization_url);
  if (!authorizationUrl) {
    await db.query(
      "UPDATE donations SET paystack_status = 'error' WHERE id = $1",
      [donation.id]
    );
    logger.error(
      `Paystack returned no usable authorization_url for ${donation.reference}`
    );
    return {
      authorizationUrl: null,
      error:
        "Paystack did not return a valid checkout link. Please try again " +
        "or use the manual payment instructions.",
    };
  }

  const gatewayReference = cleanText(data.reference) || reference;
  await db.query(
    `UPDATE donations
     SET paystack_reference = $1, paystack_status = 'initialized',
         gateway_response = $2
     WHERE id = $3`,
    [gatewayReference, payments.gatewaySnapshot(data), donation.id]
  );
  return { authorizationUrl, error: null };
}

async function findDonationByReference(db, reference) {
  if (!reference) return null;
  const result = await db.query(
    `SELECT * FROM donations
     WHERE paystack_reference = $1 OR reference = $1
     ORDER BY id DESC
     LIMIT 1`,
    [reference]
  );
  return result.rows[0] || null;
}

function receiptLocation(donation, paid = false) {
  let location = `/donate?ref=${encodeURIComponent(donation.reference)}`;
  if (paid) location += "&paid=1";
  return location;
}

export async function applyPaystackPayment(ctx, row, data) {
  const { config, db, logger } = ctx;
  const status = String(data.status ?? "").trim().toLowerCase();
  const snapshot = payments.gatewaySnapshot(data);

  if (row.payment_method !== PAYSTACK_METHOD) {
    logger.warn(
      `Ignoring Paystack transaction for non-Paystack donation ${row.reference}`
    );
    return "invalid";
  }
  const gatewayReference =
    cleanText(data.reference) || row.paystack_reference || row.reference;
  const paidAt = cleanText(data.paid_at) || now();

  if (row.status === "Confirmed") {
    if (status === "success") {
      await db.query(
        `UPDATE donations
         SET paystack_status = 'success',
             paystack_reference = COALESCE(paystack_reference, $1),
             paystack_paid_at = COALESCE(paystack_paid_at, $2),
             gateway_response = COALESCE(gateway_response, $3)
         WHERE id = $4`,
        [gatewayReference, paidAt, snapshot, row.id]
      );
    }
    return "already";
  }

  if (status !== "success") {
    const result = await db.query(
      `UPDATE donations
       SET paystack_status = $1, gateway_response = $2
       WHERE id = $3 AND status != 'Confirmed'`,
      [status || "failed", snapshot, row.id]
    );
    if (result.rowCount === 0) return "already";
    logger.warn(
      `Paystack payment for ${row.reference} finished with status ${JSON.stringify(status || "failed")}`
    );
    return "failed";
  }

  const amountRaw = data.amount;
  let paidAmount = -1;
  if (typeof amountRaw === "number" && Number.isFinite(amountRaw)) {
    paidAmount = Math.trunc(amountRaw);
  } else if (typeof amountRaw === "string" && /^[+-]?\d+$/.test(amountRaw.trim())) {
    paidAmount = Number.parseInt(amountRaw.trim(), 10);
  }
  const currency = String(data.currency ?? "").trim().toUpperCase();
  const expectedCurrency = String(config.paystackCurrency || "GHS")
    .trim()
    .toUpperCase();

  if (paidAmount !== Number(row.amount_pesewas) || currency !== expectedCurrency) {
    const result = await db.query(
      `UPDATE donations
       SET paystack_status = 'amount_mismatch', gateway_response = $1
       WHERE id = $2 AND status != 'Confirmed'`,
      [snapshot, row.id]
    );
    if (result.rowCount === 0) return "already";
    logger.error(
      `Paystack amount mismatch for ${row.reference}: expected ${row.amount_pesewas} ${expectedCurrency}, got ${paidAmount} ${currency}`
    );
    return "mismatch";
  }

  const result = await db.query(
    `UPDATE donations
     SET status = 'Confirmed',
         paystack_status = 'success',
         paystack_reference = COALESCE($1, paystack_reference),
         paystack_paid_at = $2,
         gateway_response = $3
     WHERE id = $4 AND status != 'Confirmed'`,
    [gatewayReference, paidAt, snapshot, row.id]
  );
  if (result.rowCount === 0) return "already";

  if (row.email) {
    await sendEmail(
      config,
      logger,
      row.email,
      `Donation confirmed - ${row.reference}`,
      `Dear ${row.donor_name},\n\n` +
        `Thank you! We have received your online payment of ` +
        `GHS ${formatPesewas(row.amount_pesewas)} ` +
        `(reference ${row.reference}).\n\n` +
        `With gratitude,\n${config.siteName}`
    );
  }
  return "confirmed";
}

export function createPublicRouter(ctx) {
  const { config, db, logger } = ctx;
  const router = express.Router();

  router.all(
    "/",
    only(["GET"])(
      asyncHandler(async (req, res) => {
        const projects = await fetchProjectsWithTotals(db, 3);
        const confirmedTotal = (
          await db.query(
            "SELECT COALESCE(SUM(amount_pesewas), 0) AS total FROM donations WHERE status = 'Confirmed'"
          )
        ).rows[0].total;
        const projectBeneficiaries = (
          await db.query(
            "SELECT COALESCE(SUM(beneficiaries), 0) AS total FROM projects"
          )
        ).rows[0].total;
        const volunteerCount = (
          await db.query("SELECT COUNT(*) AS count FROM volunteers")
        ).rows[0].count;
        const projectCount = (
          await db.query("SELECT COUNT(*) AS count FROM projects")
        ).rows[0].count;

        res.render("index.html", {
          title: "Home",
          meta_description: META.home,
          projects,
          confirmed_total: confirmedTotal,
          project_beneficiaries: projectBeneficiaries,
          volunteer_count: volunteerCount,
          project_count: projectCount,
          endpoint: "public.home",
        });
      })
    )
  );

  router.all(
    "/about",
    only(["GET"])((req, res) => {
      res.render("about.html", {
        title: "About",
        meta_description: META.about,
        endpoint: "public.about",
      });
    })
  );

  router.all(
    "/projects",
    only(["GET"])(
      asyncHandler(async (req, res) => {
        const projects = await fetchProjectsWithTotals(db);
        res.render("projects.html", {
          title: "Projects",
          meta_description: META.projects,
          projects,
          endpoint: "public.projects",
        });
      })
    )
  );

  router.all(
    "/events",
    only(["GET"])(
      asyncHandler(async (req, res) => {
        const today = todayIso();
        const upcoming = (
          await db.query(
            "SELECT * FROM events WHERE event_date >= $1 ORDER BY event_date ASC",
            [today]
          )
        ).rows;
        const past = (
          await db.query(
            "SELECT * FROM events WHERE event_date < $1 OR event_date IS NULL OR event_date = '' ORDER BY event_date DESC",
            [today]
          )
        ).rows;
        res.render("events.html", {
          title: "Events",
          meta_description: META.events,
          upcoming,
          past,
          endpoint: "public.events",
        });
      })
    )
  );

  router.all(
    "/donate",
    only(["GET", "POST"])(
      asyncHandler(async (req, res) => {
        const projectRows = (
          await db.query("SELECT id, name FROM projects ORDER BY id DESC")
        ).rows;
        const isPaystackEnabled = paystackEnabled(config);
        const availableMethods = PAYMENT_METHODS.filter(
          (method) => method !== PAYSTACK_METHOD || isPaystackEnabled
        );

        if (req.method === "POST") {
          const form = req.body || {};
          const errors = [];

          const name = cleanText(form.name);
          const phone = cleanText(form.phone);
          const email = cleanText(form.email);
          const purpose = cleanText(form.purpose) || "General Support";
          const paymentMethod =
            cleanText(form.payment_method) || "Mobile Money";
          const projectRaw = cleanText(form.project_id);

          if (!name) {
            errors.push("Full name is required.");
          } else if (name.length > 120) {
            errors.push("Full name must be 120 characters or fewer.");
          }
          if (phone.length > 40) {
            errors.push("Phone number is too long.");
          }
          if (email && (!isValidEmail(email) || email.length > 254)) {
            errors.push("Please enter a valid email address.");
          }
          if (paymentMethod === PAYSTACK_METHOD) {
            if (!isPaystackEnabled) {
              errors.push(
                "Online payment is not available right now. Please choose " +
                  "Mobile Money or Bank Transfer."
              );
            } else if (!email) {
              errors.push(
                "An email address is required for online payments."
              );
            }
          }
          if (!isValidChoice(purpose, DONATION_PURPOSES)) {
            errors.push("Please choose a valid purpose.");
          }
          if (!isValidChoice(paymentMethod, PAYMENT_METHODS)) {
            errors.push("Please choose a valid payment method.");
          }
          const { pesewas: amountPesewas, error: amountError } =
            parseAmountToPesewas(form.amount);
          if (amountError) errors.push(amountError);

          let projectId = null;
          if (projectRaw) {
            if (!/^[+-]?\d+$/.test(projectRaw)) {
              errors.push("Please choose a valid project.");
            } else {
              projectId = Number.parseInt(projectRaw, 10);
              const exists = await db.query(
                "SELECT 1 FROM projects WHERE id = $1",
                [projectId]
              );
              if (exists.rowCount === 0) {
                errors.push("The selected project does not exist.");
                projectId = null;
              }
            }
          }

          if (errors.length) {
            for (const error of errors) req.flash("error", error);
            return res.redirect("/donate");
          }

          const reference = await generateReference(db);
          try {
            await db.query(
              `INSERT INTO donations
                (donor_name, phone, email, amount_pesewas, purpose,
                 payment_method, reference, status, project_id, created_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, 'Pending', $8, $9)`,
              [
                name,
                phone,
                email,
                amountPesewas,
                purpose,
                paymentMethod,
                reference,
                projectId,
                now(),
              ]
            );
          } catch (error) {
            if (error && error.code === "23505") {
              req.flash(
                "error",
                "We could not record your donation. Please try again."
              );
              return res.redirect("/donate");
            }
            throw error;
          }

          const amountText = `GHS ${formatPesewas(amountPesewas)}`;
          if (paymentMethod === PAYSTACK_METHOD) {
            await sendEmail(
              config,
              logger,
              config.adminEmail,
              `New online donation pledge - ${reference}`,
              `Donor: ${name}\nEmail: ${email}\nPhone: ${phone}\n` +
                `Amount: ${amountText}\nPurpose: ${purpose}\n` +
                `Method: Paystack (online checkout)\n` +
                `Reference: ${reference}\n`
            );
            const donation = (
              await db.query(
                "SELECT * FROM donations WHERE reference = $1",
                [reference]
              )
            ).rows[0];
            const { authorizationUrl, error } = await initializePaystack(
              ctx,
              req,
              donation
            );
            if (error) {
              req.flash(
                "error",
                `Donation recorded successfully. Reference: ${reference}. ` +
                  `Online payment could not be started: ${error}`
              );
              return res.redirect(`/donate?ref=${encodeURIComponent(reference)}`);
            }
            req.flash(
              "success",
              `Donation recorded successfully. Reference: ${reference}. ` +
                "Redirecting you to Paystack to complete payment."
            );
            return res.redirect(authorizationUrl);
          }

          if (email) {
            await sendEmail(
              config,
              logger,
              email,
              `Donation received - ${reference}`,
              `Dear ${name},\n\n` +
                `Thank you for supporting ${config.siteName}. ` +
                `We have recorded your pledge of ${amountText} (reference ${reference}).\n\n` +
                "Your donation is Pending until our team confirms your payment.\n\n" +
                "Payment instructions:\n" +
                `${paymentInstructionsText(config)}\n\n` +
                `Please use ${reference} as the payment reference.\n`
            );
          }
          await sendEmail(
            config,
            logger,
            config.adminEmail,
            `New donation pledge - ${reference}`,
            `Donor: ${name}\nEmail: ${email}\nPhone: ${phone}\n` +
              `Amount: ${amountText}\nPurpose: ${purpose}\n` +
              `Method: ${paymentMethod}\nReference: ${reference}\n`
          );

          req.flash(
            "success",
            `Donation recorded successfully. Reference: ${reference}. ` +
              "Follow the payment instructions below to complete it."
          );
          return res.redirect(`/donate?ref=${encodeURIComponent(reference)}`);
        }

        let receiptRef = cleanText(req.query.ref);
        let receipt = null;
        if (REFERENCE_RE.test(receiptRef || "")) {
          receipt =
            (
              await db.query("SELECT * FROM donations WHERE reference = $1", [
                receiptRef,
              ])
            ).rows[0] || null;
        }
        if (receipt === null) receiptRef = null;

        let selectedProjectId = null;
        if (req.query.project_id !== undefined) {
          const parsed = Number.parseInt(String(req.query.project_id), 10);
          if (String(parsed) === String(req.query.project_id) && Number.isFinite(parsed)) {
            selectedProjectId = parsed;
          }
        }

        res.render("donate.html", {
          title: "Donate",
          meta_description: META.donate,
          projects: projectRows,
          receipt_ref: receiptRef,
          receipt,
          paid: req.query.paid === "1",
          selected_project_id: selectedProjectId,
          purposes: DONATION_PURPOSES,
          payment_methods: availableMethods,
          paystack_enabled: isPaystackEnabled,
          endpoint: "public.donate",
        });
      })
    )
  );

  router.all(
    "/donate/pay",
    only(["POST"])(
      asyncHandler(async (req, res) => {
        const reference = cleanText((req.body || {}).reference);
        const donation = (
          await db.query("SELECT * FROM donations WHERE reference = $1", [
            reference,
          ])
        ).rows[0];
        if (!donation) {
          req.flash("error", "Donation not found.");
          return res.redirect("/donate");
        }
        if (!paystackEnabled(config)) {
          req.flash("error", "Online payment is not available right now.");
          return res.redirect(receiptLocation(donation));
        }
        if (donation.payment_method !== PAYSTACK_METHOD) {
          req.flash(
            "error",
            "This donation is not set up for online payment."
          );
          return res.redirect(receiptLocation(donation));
        }
        if (donation.status === "Confirmed") {
          req.flash("info", "This donation has already been paid and confirmed.");
          return res.redirect(receiptLocation(donation, true));
        }
        if (donation.status === "Rejected") {
          req.flash(
            "error",
            "This donation was rejected. Please contact us if this is a mistake."
          );
          return res.redirect(receiptLocation(donation));
        }
        if (!donation.email) {
          req.flash("error", "An email address is required for online payments.");
          return res.redirect(receiptLocation(donation));
        }
        const { authorizationUrl, error } = await initializePaystack(
          ctx,
          req,
          donation
        );
        if (error) {
          req.flash("error", `Online payment could not be started: ${error}`);
          return res.redirect(receiptLocation(donation));
        }
        return res.redirect(authorizationUrl);
      })
    )
  );

  router.all(
    "/payments/paystack/callback",
    only(["GET"])(
      asyncHandler(async (req, res) => {
        const reference = cleanText(req.query.reference || req.query.trxref);
        if (!reference) {
          req.flash("error", "Missing payment reference.");
          return res.redirect("/donate");
        }
        const donation = await findDonationByReference(db, reference);
        if (!donation) {
          req.flash(
            "error",
            "We could not find a donation for that payment reference."
          );
          return res.redirect("/donate");
        }

        let data;
        try {
          data = await payments.verifyTransaction(config, reference);
        } catch (error) {
          if (error instanceof payments.PaystackError) {
            await db.query(
              "UPDATE donations SET paystack_status = 'verification_failed' WHERE id = $1",
              [donation.id]
            );
            logger.warn(
              `Paystack verify failed for ${donation.reference}: ${error.message}`
            );
            req.flash(
              "error",
              "We could not verify your payment yet. If you were charged, please " +
                `contact us quoting reference ${donation.reference}.`
            );
            return res.redirect(receiptLocation(donation));
          }
          throw error;
        }

        const returnedReference = cleanText(data.reference);
        if (returnedReference && returnedReference !== reference) {
          await db.query(
            "UPDATE donations SET paystack_status = 'verification_failed' WHERE id = $1",
            [donation.id]
          );
          logger.error(
            `Paystack verify reference mismatch for ${donation.reference}: got ${returnedReference}`
          );
          req.flash(
            "error",
            "We could not verify your payment. Please contact us quoting " +
              `reference ${donation.reference}.`
          );
          return res.redirect(receiptLocation(donation));
        }

        const result = await applyPaystackPayment(ctx, donation, data);
        if (result === "confirmed") {
          req.flash(
            "success",
            `Payment received. Thank you for supporting ${config.siteName}!`
          );
          return res.redirect(receiptLocation(donation, true));
        }
        if (result === "already") {
          req.flash("info", "This donation is already confirmed. Thank you!");
          return res.redirect(receiptLocation(donation, true));
        }
        if (result === "mismatch") {
          req.flash(
            "error",
            "The payment amount did not match this pledge. Please contact us " +
              `quoting reference ${donation.reference}.`
          );
          return res.redirect(receiptLocation(donation));
        }
        if (result === "invalid") {
          req.flash(
            "error",
            "We could not apply that payment to this donation. Please contact " +
              `us quoting reference ${donation.reference}.`
          );
          return res.redirect(receiptLocation(donation));
        }
        req.flash(
          "error",
          "Your payment was not completed. You can try again below or use the " +
            "manual payment instructions."
        );
        return res.redirect(receiptLocation(donation));
      })
    )
  );

  router.all(
    "/payments/paystack/webhook",
    only(["POST"])(
      asyncHandler(async (req, res) => {
        const rawBody = Buffer.isBuffer(req.body)
          ? req.body
          : Buffer.from(typeof req.body === "string" ? req.body : "");
        const signature = req.get("x-paystack-signature") || "";
        if (!payments.verifyWebhookSignature(config, rawBody, signature)) {
          logger.warn("Rejected Paystack webhook with an invalid signature.");
          return res.status(401).json({ status: "invalid signature" });
        }

        let payload;
        try {
          payload = JSON.parse(rawBody.toString("utf8"));
        } catch {
          return res.status(400).json({ status: "invalid payload" });
        }
        if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
          return res.status(400).json({ status: "invalid payload" });
        }

        const event = String(payload.event || "");
        let data = payload.data;
        if (!data || typeof data !== "object" || Array.isArray(data)) data = {};
        const reference = cleanText(data.reference);
        if (!reference) return res.json({ status: "ok" });

        const donation = await findDonationByReference(db, reference);
        if (!donation) {
          logger.info(`Paystack webhook for unknown reference ${reference}`);
          return res.json({ status: "ok" });
        }

        if (event === "charge.success") {
          const result = await applyPaystackPayment(ctx, donation, data);
          logger.info(
            `Paystack webhook charge.success for ${donation.reference} -> ${result}`
          );
        } else if (event === "charge.failed") {
          if (donation.status === "Confirmed") {
            logger.info(
              `Ignoring Paystack charge.failed for already confirmed donation ${donation.reference}`
            );
          } else {
            await db.query(
              "UPDATE donations SET paystack_status = $1, gateway_response = $2 WHERE id = $3",
              ["failed", payments.gatewaySnapshot(data), donation.id]
            );
            logger.info(
              `Paystack webhook charge.failed for ${donation.reference}`
            );
          }
        } else {
          logger.info(`Ignoring Paystack webhook event ${event}`);
        }
        return res.json({ status: "ok" });
      })
    )
  );

  router.all(
    "/volunteer",
    only(["GET", "POST"])(
      asyncHandler(async (req, res) => {
        if (req.method === "POST") {
          const form = req.body || {};
          const errors = [];
          const name = cleanText(form.name);
          const phone = cleanText(form.phone);
          const email = cleanText(form.email);
          const skills = cleanText(form.skills);
          const availability = cleanText(form.availability) || "Both";

          if (!name) errors.push("Your name is required.");
          else if (name.length > 120)
            errors.push("Name must be 120 characters or fewer.");
          if (phone.length > 40) errors.push("Phone number is too long.");
          if (email && (!isValidEmail(email) || email.length > 254)) {
            errors.push("Please enter a valid email address.");
          }
          if (!isValidChoice(availability, VOLUNTEER_AVAILABILITY)) {
            errors.push("Please choose a valid availability option.");
          }
          if (skills.length > 1000) {
            errors.push("Skills description is too long.");
          }

          if (errors.length) {
            for (const error of errors) req.flash("error", error);
            return res.redirect("/volunteer");
          }

          let duplicate;
          if (email) {
            duplicate = (
              await db.query(
                "SELECT id FROM volunteers WHERE lower(email) = lower($1)",
                [email]
              )
            ).rows[0];
          } else if (phone) {
            duplicate = (
              await db.query(
                "SELECT id FROM volunteers WHERE lower(name) = lower($1) AND phone = $2",
                [name, phone]
              )
            ).rows[0];
          } else {
            duplicate = (
              await db.query(
                "SELECT id FROM volunteers WHERE lower(name) = lower($1) " +
                  "AND COALESCE(phone, '') = '' AND COALESCE(email, '') = ''",
                [name]
              )
            ).rows[0];
          }
          if (duplicate) {
            req.flash(
              "info",
              "You are already registered as a volunteer. We will be in touch."
            );
            return res.redirect("/volunteer");
          }

          await db.query(
            `INSERT INTO volunteers
              (name, phone, email, skills, availability, created_at)
             VALUES ($1, $2, $3, $4, $5, $6)`,
            [name, phone, email, skills, availability, now()]
          );
          await sendEmail(
            config,
            logger,
            config.adminEmail,
            "New volunteer sign-up",
            `Name: ${name}\nPhone: ${phone}\nEmail: ${email}\n` +
              `Availability: ${availability}\nSkills: ${skills}\n`
          );
          req.flash(
            "success",
            "Thank you for volunteering with KOFDOM Foundation!"
          );
          return res.redirect("/volunteer");
        }

        res.render("volunteer.html", {
          title: "Volunteer",
          meta_description: META.volunteer,
          availability_options: VOLUNTEER_AVAILABILITY,
          endpoint: "public.volunteer",
        });
      })
    )
  );

  router.all(
    "/contact",
    only(["GET", "POST"])(
      asyncHandler(async (req, res) => {
        if (req.method === "POST") {
          const form = req.body || {};
          const errors = [];
          const name = cleanText(form.name);
          const email = cleanText(form.email);
          const phone = cleanText(form.phone);
          const subject = cleanText(form.subject);
          const body = cleanText(form.body);

          if (!name) errors.push("Your name is required.");
          else if (name.length > 120)
            errors.push("Name must be 120 characters or fewer.");
          if (!email || !isValidEmail(email) || email.length > 254) {
            errors.push("Please enter a valid email address.");
          }
          if (phone.length > 40) errors.push("Phone number is too long.");
          if (subject.length > 200) errors.push("Subject is too long.");
          if (!body) errors.push("Please enter a message.");
          else if (body.length > 5000) {
            errors.push("Message must be 5000 characters or fewer.");
          }

          if (errors.length) {
            for (const error of errors) req.flash("error", error);
            return res.redirect("/contact");
          }

          await db.query(
            `INSERT INTO messages (name, email, phone, subject, body, handled, created_at)
             VALUES ($1, $2, $3, $4, $5, 0, $6)`,
            [name, email, phone, subject || "General enquiry", body, now()]
          );
          await sendEmail(
            config,
            logger,
            config.adminEmail,
            `New contact message: ${subject || "General enquiry"}`,
            `From: ${name} <${email}>\nPhone: ${phone}\n\n${body}\n`
          );
          req.flash(
            "success",
            "Thank you for your message. We will get back to you shortly."
          );
          return res.redirect("/contact");
        }

        res.render("contact.html", {
          title: "Contact",
          meta_description: META.contact,
          endpoint: "public.contact",
        });
      })
    )
  );

  router.all(
    "/robots.txt",
    only(["GET"])((req, res) => {
      const baseUrl = `${req.protocol}://${req.get("host")}`;
      const lines = [
        "User-agent: *",
        "Disallow: /admin",
        `Sitemap: ${baseUrl}/sitemap.xml`,
      ];
      res.type("text/plain").send(`${lines.join("\n")}\n`);
    })
  );

  router.all(
    "/sitemap.xml",
    only(["GET"])((req, res) => {
      const baseUrl = `${req.protocol}://${req.get("host")}`;
      const paths = [
        "/",
        "/about",
        "/projects",
        "/events",
        "/volunteer",
        "/donate",
        "/contact",
      ];
      const entries = paths
        .map((p) => `<url><loc>${baseUrl}${p}</loc></url>`)
        .join("");
      const xml = `<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${entries}</urlset>`;
      res.type("application/xml").send(xml);
    })
  );

  router.all(
    "/favicon.ico",
    only(["GET"])((req, res) => {
      res.sendFile(path.join(ROOT_DIR, "static", "favicon.ico"));
    })
  );

  return router;
}
