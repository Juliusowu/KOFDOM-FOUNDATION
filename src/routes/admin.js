/** Administration routes: authentication, dashboard, CRUD, reports, CSV exports. */

import express from "express";

import { verifyPassword, hashPassword } from "../auth.js";
import { now, fetchPage } from "../db.js";
import { sendEmail } from "../mail.js";
import { formatPesewas, parseNonNegativePesewas } from "../money.js";
import {
  PROJECT_STATUSES,
  VOLUNTEER_AVAILABILITY,
  cleanText,
  isValidChoice,
  isValidEmail,
  parseIsoDate,
  parseNonNegativeInt,
} from "../validation.js";
import {
  asyncHandler,
  only,
  parsePage,
  renderError,
} from "./common.js";

export const DONATION_STATUSES = ["Pending", "Confirmed", "Rejected"];

// ---------------------------------------------------------------------------
// Validators
// ---------------------------------------------------------------------------

function validateBeneficiary(form) {
  const data = {
    name: cleanText(form.name),
    phone: cleanText(form.phone),
    location: cleanText(form.location),
    category: cleanText(form.category),
    assistance: cleanText(form.assistance),
    notes: cleanText(form.notes),
  };
  const errors = [];
  if (!data.name) errors.push("Name is required.");
  else if (data.name.length > 120) {
    errors.push("Name must be 120 characters or fewer.");
  }
  const limits = {
    phone: [40, "Phone number is too long."],
    location: [120, "Location is too long."],
    category: [80, "Category is too long."],
    assistance: [2000, "Assistance description is too long."],
    notes: [2000, "Notes are too long."],
  };
  for (const [field, [limit, message]] of Object.entries(limits)) {
    if (data[field].length > limit) errors.push(message);
  }
  return { data, errors };
}

function validateProject(form) {
  const name = cleanText(form.name);
  const description = cleanText(form.description);
  const status = cleanText(form.status) || "Active";
  const errors = [];
  if (!name) errors.push("Project name is required.");
  else if (name.length > 150) {
    errors.push("Project name must be 150 characters or fewer.");
  }
  if (description.length > 5000) errors.push("Description is too long.");

  const target = parseNonNegativePesewas(form.target, "Funding target");
  if (target.error) errors.push(target.error);
  const raised = parseNonNegativePesewas(
    form.raised,
    "Offline funds received"
  );
  if (raised.error) errors.push(raised.error);
  const beneficiaries = parseNonNegativeInt(
    form.beneficiaries,
    "Number of beneficiaries"
  );
  if (beneficiaries.error) errors.push(beneficiaries.error);
  if (!isValidChoice(status, PROJECT_STATUSES)) {
    errors.push("Please choose a valid project status.");
  }
  return {
    data: {
      name,
      description,
      target_pesewas: target.pesewas,
      raised_pesewas: raised.pesewas,
      beneficiaries: beneficiaries.value,
      status,
    },
    errors,
  };
}

function validateVolunteerAdmin(form) {
  const data = {
    name: cleanText(form.name),
    phone: cleanText(form.phone),
    email: cleanText(form.email),
    skills: cleanText(form.skills),
    availability: cleanText(form.availability),
  };
  const errors = [];
  if (!data.name) errors.push("Name is required.");
  else if (data.name.length > 120) {
    errors.push("Name must be 120 characters or fewer.");
  }
  if (data.phone.length > 40) errors.push("Phone number is too long.");
  if (
    data.email &&
    (!isValidEmail(data.email) || data.email.length > 254)
  ) {
    errors.push("Please enter a valid email address.");
  }
  if (data.skills.length > 1000) {
    errors.push("Skills description is too long.");
  }
  if (!isValidChoice(data.availability, VOLUNTEER_AVAILABILITY)) {
    errors.push("Please choose a valid availability option.");
  }
  return { data, errors };
}

function validateEvent(form) {
  const title = cleanText(form.title);
  const description = cleanText(form.description);
  const location = cleanText(form.location);
  const eventDate = parseIsoDate(form.event_date, "Event date");
  const errors = [];
  if (!title) errors.push("Event title is required.");
  else if (title.length > 150) {
    errors.push("Event title must be 150 characters or fewer.");
  }
  if (description.length > 5000) errors.push("Description is too long.");
  if (location.length > 150) errors.push("Location is too long.");
  if (eventDate.error) errors.push(eventDate.error);
  return {
    data: {
      title,
      description,
      location,
      event_date: eventDate.value,
    },
    errors,
  };
}

// ---------------------------------------------------------------------------
// CSV exports
// ---------------------------------------------------------------------------

const EXPORTS = {
  donations: {
    headers: [
      "id",
      "donor_name",
      "phone",
      "email",
      "amount_pesewas",
      "purpose",
      "payment_method",
      "reference",
      "status",
      "project_id",
      "created_at",
      "paystack_reference",
      "paystack_status",
      "paystack_paid_at",
      "gateway_response",
    ],
    sql: `SELECT id, donor_name, phone, email, amount_pesewas, purpose,
                 payment_method, reference, status, project_id, created_at,
                 paystack_reference, paystack_status, paystack_paid_at,
                 gateway_response
          FROM donations ORDER BY id DESC`,
  },
  beneficiaries: {
    headers: [
      "id",
      "name",
      "phone",
      "location",
      "category",
      "assistance",
      "notes",
      "created_at",
    ],
    sql: `SELECT id, name, phone, location, category, assistance, notes, created_at
          FROM beneficiaries ORDER BY id DESC`,
  },
  volunteers: {
    headers: [
      "id",
      "name",
      "phone",
      "email",
      "skills",
      "availability",
      "created_at",
    ],
    sql: `SELECT id, name, phone, email, skills, availability, created_at
          FROM volunteers ORDER BY id DESC`,
  },
  projects: {
    headers: [
      "id",
      "name",
      "description",
      "target_pesewas",
      "raised_pesewas",
      "beneficiaries",
      "status",
      "created_at",
    ],
    sql: `SELECT id, name, description, target_pesewas, raised_pesewas,
                 beneficiaries, status, created_at
          FROM projects ORDER BY id DESC`,
  },
  events: {
    headers: ["id", "title", "description", "event_date", "location", "created_at"],
    sql: `SELECT id, title, description, event_date, location, created_at
          FROM events ORDER BY id DESC`,
  },
  messages: {
    headers: [
      "id",
      "name",
      "email",
      "phone",
      "subject",
      "body",
      "handled",
      "created_at",
    ],
    sql: `SELECT id, name, email, phone, subject, body, handled, created_at
          FROM messages ORDER BY id DESC`,
  },
};

function csvField(value) {
  if (value === null || value === undefined) return "";
  let text = String(value);
  if (/[",\r\n]/.test(text)) {
    text = `"${text.replace(/"/g, '""')}"`;
  }
  return text;
}

function toCsv(headers, rows) {
  const lines = [headers.map(csvField).join(",")];
  for (const row of rows) {
    lines.push(headers.map((column) => csvField(row[column])).join(","));
  }
  return `${lines.join("\r\n")}\r\n`;
}

// ---------------------------------------------------------------------------
// Router
// ---------------------------------------------------------------------------

export function createAdminRouter(ctx) {
  const { config, db, logger, limiter } = ctx;
  const router = express.Router();

  const requireAdmin = (req, res, next) => {
    if (req.session && req.session.admin) return next();
    req.flash("error", "Please log in as administrator.");
    return res.redirect("/admin/login");
  };

  async function getDonationOrRedirect(req, res, donationId) {
    const row = (
      await db.query("SELECT * FROM donations WHERE id = $1", [donationId])
    ).rows[0];
    if (!row) req.flash("error", "Donation not found.");
    return row || null;
  }

  // -- Authentication -------------------------------------------------------

  router.all(
    "/admin/login",
    only(["GET", "POST"])(
      asyncHandler(async (req, res) => {
        if (req.session.admin) return res.redirect("/admin");

        if (req.method === "POST") {
          const form = req.body || {};
          const username = cleanText(form.username);
          const password = form.password ? String(form.password) : "";
          const clientKey = req.ip || "unknown";

          const retryAfter = limiter.retryAfter(clientKey);
          if (retryAfter > 0) {
            const minutes = Math.max(1, Math.ceil(retryAfter / 60));
            req.flash(
              "error",
              `Too many failed login attempts. Please try again in about ${minutes} minute(s).`
            );
            return res.status(429).render("admin/login.html", {
              title: "Admin Login",
              endpoint: "admin.login",
            });
          }

          const user = (
            await db.query("SELECT * FROM admin_users WHERE username = $1", [
              username,
            ])
          ).rows[0];

          if (user && verifyPassword(password, user.password_hash)) {
            limiter.reset(clientKey);
            await new Promise((resolve, reject) => {
              req.session.regenerate((error) =>
                error ? reject(error) : resolve()
              );
            });
            req.session.admin = true;
            req.session.admin_username = user.username;
            req.session.flash = [
              {
                category: "success",
                message: `Welcome back, ${user.username}.`,
              },
            ];
            return res.redirect("/admin");
          }

          limiter.recordFailure(clientKey);
          req.flash("error", "Invalid username or password.");
          if (req.method === "POST") {
            return res.status(401).render("admin/login.html", {
              title: "Admin Login",
              endpoint: "admin.login",
            });
          }
        }

        return res.render("admin/login.html", {
          title: "Admin Login",
          endpoint: "admin.login",
        });
      })
    )
  );

  router.all(
    "/admin/logout",
    only(["POST"])((req, res) => {
      if (req.session) {
        delete req.session.admin;
        delete req.session.admin_username;
        delete req.session.csrfToken;
      }
      req.flash("info", "You have been logged out.");
      return res.redirect("/");
    })
  );

  router.all(
    "/admin/password",
    only(["GET", "POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        if (req.method === "POST") {
          const form = req.body || {};
          const currentPassword = form.current_password
            ? String(form.current_password)
            : "";
          const newPassword = form.new_password
            ? String(form.new_password)
            : "";
          const confirmPassword = form.confirm_password
            ? String(form.confirm_password)
            : "";

          const user = (
            await db.query(
              "SELECT * FROM admin_users WHERE username = $1",
              [req.session.admin_username]
            )
          ).rows[0];

          const errors = [];
          if (
            !user ||
            !verifyPassword(currentPassword, user.password_hash)
          ) {
            errors.push("Current password is incorrect.");
          }
          if (newPassword.length < 8) {
            errors.push("New password must be at least 8 characters long.");
          }
          if (newPassword !== confirmPassword) {
            errors.push("New password and confirmation do not match.");
          }
          if (errors.length) {
            for (const error of errors) req.flash("error", error);
            return res.redirect("/admin/password");
          }

          await db.query(
            "UPDATE admin_users SET password_hash = $1 WHERE id = $2",
            [hashPassword(newPassword), user.id]
          );
          req.flash("success", "Password updated successfully.");
          return res.redirect("/admin/password");
        }

        return res.render("admin/password.html", {
          title: "Change Password",
          endpoint: "admin.password",
        });
      })
    )
  );

  // -- Dashboard ------------------------------------------------------------

  router.all(
    "/admin",
    only(["GET"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const confirmedTotal = (
          await db.query(
            "SELECT COALESCE(SUM(amount_pesewas), 0) AS total FROM donations WHERE status = 'Confirmed'"
          )
        ).rows[0].total;
        const pendingTotal = (
          await db.query(
            "SELECT COALESCE(SUM(amount_pesewas), 0) AS total FROM donations WHERE status = 'Pending'"
          )
        ).rows[0].total;
        const beneficiaryRecords = (
          await db.query("SELECT COUNT(*) AS count FROM beneficiaries")
        ).rows[0].count;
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
        const eventCount = (
          await db.query("SELECT COUNT(*) AS count FROM events")
        ).rows[0].count;
        const unreadMessages = (
          await db.query(
            "SELECT COUNT(*) AS count FROM messages WHERE handled = 0"
          )
        ).rows[0].count;
        const recentDonations = (
          await db.query(
            `SELECT d.*, p.name AS project_name
             FROM donations d
             LEFT JOIN projects p ON p.id = d.project_id
             ORDER BY d.id DESC
             LIMIT 8`
          )
        ).rows;

        res.render("admin/dashboard.html", {
          title: "Admin Dashboard",
          endpoint: "admin.dashboard",
          confirmed_total: confirmedTotal,
          pending_total: pendingTotal,
          beneficiary_records: beneficiaryRecords,
          project_beneficiaries: projectBeneficiaries,
          volunteer_count: volunteerCount,
          project_count: projectCount,
          event_count: eventCount,
          unread_messages: unreadMessages,
          recent_donations: recentDonations,
        });
      })
    )
  );

  // -- Donations ------------------------------------------------------------

  router.all(
    "/admin/donations",
    only(["GET"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const q = cleanText(req.query.q);
        let status = cleanText(req.query.status);
        if (!DONATION_STATUSES.includes(status)) status = "";

        const where = [];
        const params = [];
        if (q) {
          const like = `%${q}%`;
          const p1 = params.push(like);
          const p2 = params.push(like);
          const p3 = params.push(like);
          const p4 = params.push(like);
          where.push(
            `(d.donor_name ILIKE $${p1} OR d.reference ILIKE $${p2} ` +
              `OR COALESCE(d.email, '') ILIKE $${p3} OR COALESCE(d.phone, '') ILIKE $${p4})`
          );
        }
        if (status) {
          const p = params.push(status);
          where.push(`d.status = $${p}`);
        }
        const whereSql = where.length ? ` WHERE ${where.join(" AND ")}` : "";
        const selectSql =
          "SELECT d.*, p.name AS project_name FROM donations d " +
          "LEFT JOIN projects p ON p.id = d.project_id" +
          whereSql +
          " ORDER BY d.id DESC";
        const countSql = `SELECT COUNT(*) AS count FROM donations d${whereSql}`;
        const { rows, page, pages, total } = await fetchPage(
          db,
          selectSql,
          countSql,
          params,
          parsePage(req.query.page),
          10
        );

        res.render("admin/donations.html", {
          title: "Donations",
          endpoint: "admin.donations",
          donations: rows,
          page,
          pages,
          total,
          q,
          status,
        });
      })
    )
  );

  router.all(
    "/admin/donations/:donationId(\\d+)/confirm",
    only(["POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const donationId = Number.parseInt(req.params.donationId, 10);
        const row = await getDonationOrRedirect(req, res, donationId);
        if (!row) return res.redirect("/admin/donations");

        if (row.status === "Confirmed") {
          req.flash("info", "Donation is already confirmed.");
          return res.redirect("/admin/donations");
        }

        await db.query(
          "UPDATE donations SET status = 'Confirmed' WHERE id = $1",
          [donationId]
        );
        req.flash("success", "Donation confirmed.");

        if (row.email) {
          await sendEmail(
            config,
            logger,
            row.email,
            `Donation confirmed - ${row.reference}`,
            `Dear ${row.donor_name},\n\n` +
              `Thank you! Your donation of GHS ${formatPesewas(row.amount_pesewas)} ` +
              `(reference ${row.reference}) has been confirmed.\n\n` +
              `With gratitude,\n${config.siteName}`
          );
        }
        return res.redirect("/admin/donations");
      })
    )
  );

  router.all(
    "/admin/donations/:donationId(\\d+)/reject",
    only(["POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const donationId = Number.parseInt(req.params.donationId, 10);
        const row = await getDonationOrRedirect(req, res, donationId);
        if (!row) return res.redirect("/admin/donations");

        if (row.status === "Rejected") {
          req.flash("info", "Donation is already rejected.");
          return res.redirect("/admin/donations");
        }
        await db.query(
          "UPDATE donations SET status = 'Rejected' WHERE id = $1",
          [donationId]
        );
        req.flash("success", "Donation rejected.");
        return res.redirect("/admin/donations");
      })
    )
  );

  router.all(
    "/admin/donations/:donationId(\\d+)/delete",
    only(["POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const donationId = Number.parseInt(req.params.donationId, 10);
        const result = await db.query(
          "DELETE FROM donations WHERE id = $1",
          [donationId]
        );
        req.flash(
          result.rowCount === 0 ? "error" : "success",
          result.rowCount === 0 ? "Donation not found." : "Donation deleted."
        );
        return res.redirect("/admin/donations");
      })
    )
  );

  // -- Beneficiaries --------------------------------------------------------

  router.all(
    "/admin/beneficiaries",
    only(["GET", "POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        if (req.method === "POST") {
          const { data, errors } = validateBeneficiary(req.body || {});
          if (errors.length) {
            for (const error of errors) req.flash("error", error);
            return res.redirect("/admin/beneficiaries");
          }
          await db.query(
            `INSERT INTO beneficiaries
              (name, phone, location, category, assistance, notes, created_at)
             VALUES ($1, $2, $3, $4, $5, $6, $7)`,
            [
              data.name,
              data.phone,
              data.location,
              data.category,
              data.assistance,
              data.notes,
              now(),
            ]
          );
          req.flash("success", "Beneficiary added successfully.");
          return res.redirect("/admin/beneficiaries");
        }

        const q = cleanText(req.query.q);
        const where = [];
        const params = [];
        if (q) {
          const like = `%${q}%`;
          const p1 = params.push(like);
          const p2 = params.push(like);
          const p3 = params.push(like);
          const p4 = params.push(like);
          where.push(
            `(name ILIKE $${p1} OR COALESCE(location, '') ILIKE $${p2} ` +
              `OR COALESCE(category, '') ILIKE $${p3} OR COALESCE(phone, '') ILIKE $${p4})`
          );
        }
        const whereSql = where.length ? ` WHERE ${where.join(" AND ")}` : "";
        const { rows, page, pages, total } = await fetchPage(
          db,
          `SELECT * FROM beneficiaries${whereSql} ORDER BY id DESC`,
          `SELECT COUNT(*) AS count FROM beneficiaries${whereSql}`,
          params,
          parsePage(req.query.page),
          10
        );
        res.render("admin/beneficiaries.html", {
          title: "Beneficiaries",
          endpoint: "admin.beneficiaries",
          beneficiaries: rows,
          page,
          pages,
          total,
          q,
        });
      })
    )
  );

  router.all(
    "/admin/beneficiaries/:itemId(\\d+)/edit",
    only(["GET", "POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const itemId = Number.parseInt(req.params.itemId, 10);
        const item = (
          await db.query("SELECT * FROM beneficiaries WHERE id = $1", [itemId])
        ).rows[0];
        if (!item) {
          req.flash("error", "Beneficiary not found.");
          return res.redirect("/admin/beneficiaries");
        }
        if (req.method === "POST") {
          const { data, errors } = validateBeneficiary(req.body || {});
          if (errors.length) {
            for (const error of errors) req.flash("error", error);
            return res.redirect(`/admin/beneficiaries/${itemId}/edit`);
          }
          await db.query(
            `UPDATE beneficiaries
             SET name = $1, phone = $2, location = $3, category = $4,
                 assistance = $5, notes = $6
             WHERE id = $7`,
            [
              data.name,
              data.phone,
              data.location,
              data.category,
              data.assistance,
              data.notes,
              itemId,
            ]
          );
          req.flash("success", "Beneficiary updated successfully.");
          return res.redirect("/admin/beneficiaries");
        }
        return res.render("admin/beneficiary_edit.html", {
          title: "Edit Beneficiary",
          endpoint: "admin.edit_beneficiary",
          item,
        });
      })
    )
  );

  router.all(
    "/admin/beneficiaries/:itemId(\\d+)/delete",
    only(["POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const itemId = Number.parseInt(req.params.itemId, 10);
        const result = await db.query(
          "DELETE FROM beneficiaries WHERE id = $1",
          [itemId]
        );
        req.flash(
          result.rowCount === 0 ? "error" : "success",
          result.rowCount === 0
            ? "Beneficiary not found."
            : "Beneficiary deleted."
        );
        return res.redirect("/admin/beneficiaries");
      })
    )
  );

  // -- Volunteers -----------------------------------------------------------

  router.all(
    "/admin/volunteers",
    only(["GET"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const q = cleanText(req.query.q);
        const where = [];
        const params = [];
        if (q) {
          const like = `%${q}%`;
          const p1 = params.push(like);
          const p2 = params.push(like);
          const p3 = params.push(like);
          const p4 = params.push(like);
          where.push(
            `(name ILIKE $${p1} OR COALESCE(email, '') ILIKE $${p2} ` +
              `OR COALESCE(phone, '') ILIKE $${p3} OR COALESCE(skills, '') ILIKE $${p4})`
          );
        }
        const whereSql = where.length ? ` WHERE ${where.join(" AND ")}` : "";
        const { rows, page, pages, total } = await fetchPage(
          db,
          `SELECT * FROM volunteers${whereSql} ORDER BY id DESC`,
          `SELECT COUNT(*) AS count FROM volunteers${whereSql}`,
          params,
          parsePage(req.query.page),
          10
        );
        res.render("admin/volunteers.html", {
          title: "Volunteers",
          endpoint: "admin.volunteers",
          volunteers: rows,
          page,
          pages,
          total,
          q,
        });
      })
    )
  );

  router.all(
    "/admin/volunteers/:itemId(\\d+)/edit",
    only(["GET", "POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const itemId = Number.parseInt(req.params.itemId, 10);
        const item = (
          await db.query("SELECT * FROM volunteers WHERE id = $1", [itemId])
        ).rows[0];
        if (!item) {
          req.flash("error", "Volunteer not found.");
          return res.redirect("/admin/volunteers");
        }
        if (req.method === "POST") {
          const { data, errors } = validateVolunteerAdmin(req.body || {});
          if (errors.length) {
            for (const error of errors) req.flash("error", error);
            return res.redirect(`/admin/volunteers/${itemId}/edit`);
          }
          await db.query(
            `UPDATE volunteers
             SET name = $1, phone = $2, email = $3, skills = $4, availability = $5
             WHERE id = $6`,
            [
              data.name,
              data.phone,
              data.email,
              data.skills,
              data.availability,
              itemId,
            ]
          );
          req.flash("success", "Volunteer updated successfully.");
          return res.redirect("/admin/volunteers");
        }
        return res.render("admin/volunteer_edit.html", {
          title: "Edit Volunteer",
          endpoint: "admin.edit_volunteer",
          item,
          availability_options: VOLUNTEER_AVAILABILITY,
        });
      })
    )
  );

  router.all(
    "/admin/volunteers/:itemId(\\d+)/delete",
    only(["POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const itemId = Number.parseInt(req.params.itemId, 10);
        const result = await db.query(
          "DELETE FROM volunteers WHERE id = $1",
          [itemId]
        );
        req.flash(
          result.rowCount === 0 ? "error" : "success",
          result.rowCount === 0
            ? "Volunteer not found."
            : "Volunteer deleted."
        );
        return res.redirect("/admin/volunteers");
      })
    )
  );

  // -- Projects -------------------------------------------------------------

  router.all(
    "/admin/projects",
    only(["GET", "POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        if (req.method === "POST") {
          const { data, errors } = validateProject(req.body || {});
          if (errors.length) {
            for (const error of errors) req.flash("error", error);
            return res.redirect("/admin/projects");
          }
          await db.query(
            `INSERT INTO projects
              (name, description, target_pesewas, raised_pesewas,
               beneficiaries, status, created_at)
             VALUES ($1, $2, $3, $4, $5, $6, $7)`,
            [
              data.name,
              data.description,
              data.target_pesewas,
              data.raised_pesewas,
              data.beneficiaries,
              data.status,
              now(),
            ]
          );
          req.flash("success", "Project added successfully.");
          return res.redirect("/admin/projects");
        }

        const { rows, page, pages, total } = await fetchPage(
          db,
          "SELECT * FROM projects ORDER BY id DESC",
          "SELECT COUNT(*) AS count FROM projects",
          [],
          parsePage(req.query.page),
          10
        );
        res.render("admin/projects.html", {
          title: "Projects",
          endpoint: "admin.projects",
          projects: rows,
          page,
          pages,
          total,
        });
      })
    )
  );

  router.all(
    "/admin/projects/:itemId(\\d+)/edit",
    only(["GET", "POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const itemId = Number.parseInt(req.params.itemId, 10);
        const item = (
          await db.query("SELECT * FROM projects WHERE id = $1", [itemId])
        ).rows[0];
        if (!item) {
          req.flash("error", "Project not found.");
          return res.redirect("/admin/projects");
        }
        if (req.method === "POST") {
          const { data, errors } = validateProject(req.body || {});
          if (errors.length) {
            for (const error of errors) req.flash("error", error);
            return res.redirect(`/admin/projects/${itemId}/edit`);
          }
          await db.query(
            `UPDATE projects
             SET name = $1, description = $2, target_pesewas = $3,
                 raised_pesewas = $4, beneficiaries = $5, status = $6
             WHERE id = $7`,
            [
              data.name,
              data.description,
              data.target_pesewas,
              data.raised_pesewas,
              data.beneficiaries,
              data.status,
              itemId,
            ]
          );
          req.flash("success", "Project updated successfully.");
          return res.redirect("/admin/projects");
        }
        const targetInput = `${Math.floor(item.target_pesewas / 100)}.${String(item.target_pesewas % 100).padStart(2, "0")}`;
        const raisedInput = `${Math.floor(item.raised_pesewas / 100)}.${String(item.raised_pesewas % 100).padStart(2, "0")}`;
        return res.render("admin/project_edit.html", {
          title: "Edit Project",
          endpoint: "admin.edit_project",
          item: { ...item, target_input: targetInput, raised_input: raisedInput },
          status_options: PROJECT_STATUSES,
        });
      })
    )
  );

  router.all(
    "/admin/projects/:itemId(\\d+)/delete",
    only(["POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const itemId = Number.parseInt(req.params.itemId, 10);
        const result = await db.query(
          "DELETE FROM projects WHERE id = $1",
          [itemId]
        );
        req.flash(
          result.rowCount === 0 ? "error" : "success",
          result.rowCount === 0
            ? "Project not found."
            : "Project deleted. Linked donations were kept and unassigned."
        );
        return res.redirect("/admin/projects");
      })
    )
  );

  // -- Events ---------------------------------------------------------------

  router.all(
    "/admin/events",
    only(["GET", "POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        if (req.method === "POST") {
          const { data, errors } = validateEvent(req.body || {});
          if (errors.length) {
            for (const error of errors) req.flash("error", error);
            return res.redirect("/admin/events");
          }
          await db.query(
            `INSERT INTO events (title, description, event_date, location, created_at)
             VALUES ($1, $2, $3, $4, $5)`,
            [
              data.title,
              data.description,
              data.event_date,
              data.location,
              now(),
            ]
          );
          req.flash("success", "Event added successfully.");
          return res.redirect("/admin/events");
        }

        const { rows, page, pages, total } = await fetchPage(
          db,
          "SELECT * FROM events ORDER BY event_date DESC, id DESC",
          "SELECT COUNT(*) AS count FROM events",
          [],
          parsePage(req.query.page),
          10
        );
        res.render("admin/events.html", {
          title: "Events",
          endpoint: "admin.events",
          events: rows,
          page,
          pages,
          total,
        });
      })
    )
  );

  router.all(
    "/admin/events/:itemId(\\d+)/edit",
    only(["GET", "POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const itemId = Number.parseInt(req.params.itemId, 10);
        const item = (
          await db.query("SELECT * FROM events WHERE id = $1", [itemId])
        ).rows[0];
        if (!item) {
          req.flash("error", "Event not found.");
          return res.redirect("/admin/events");
        }
        if (req.method === "POST") {
          const { data, errors } = validateEvent(req.body || {});
          if (errors.length) {
            for (const error of errors) req.flash("error", error);
            return res.redirect(`/admin/events/${itemId}/edit`);
          }
          await db.query(
            `UPDATE events
             SET title = $1, description = $2, event_date = $3, location = $4
             WHERE id = $5`,
            [data.title, data.description, data.event_date, data.location, itemId]
          );
          req.flash("success", "Event updated successfully.");
          return res.redirect("/admin/events");
        }
        return res.render("admin/event_edit.html", {
          title: "Edit Event",
          endpoint: "admin.edit_event",
          item,
        });
      })
    )
  );

  router.all(
    "/admin/events/:itemId(\\d+)/delete",
    only(["POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const itemId = Number.parseInt(req.params.itemId, 10);
        const result = await db.query("DELETE FROM events WHERE id = $1", [
          itemId,
        ]);
        req.flash(
          result.rowCount === 0 ? "error" : "success",
          result.rowCount === 0 ? "Event not found." : "Event deleted."
        );
        return res.redirect("/admin/events");
      })
    )
  );

  // -- Contact messages -----------------------------------------------------

  router.all(
    "/admin/messages",
    only(["GET"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const q = cleanText(req.query.q);
        const where = [];
        const params = [];
        if (q) {
          const like = `%${q}%`;
          const p1 = params.push(like);
          const p2 = params.push(like);
          const p3 = params.push(like);
          const p4 = params.push(like);
          where.push(
            `(name ILIKE $${p1} OR COALESCE(email, '') ILIKE $${p2} ` +
              `OR COALESCE(subject, '') ILIKE $${p3} OR body ILIKE $${p4})`
          );
        }
        const whereSql = where.length ? ` WHERE ${where.join(" AND ")}` : "";
        const { rows, page, pages, total } = await fetchPage(
          db,
          `SELECT * FROM messages${whereSql} ORDER BY handled ASC, id DESC`,
          `SELECT COUNT(*) AS count FROM messages${whereSql}`,
          params,
          parsePage(req.query.page),
          10
        );
        res.render("admin/messages.html", {
          title: "Messages",
          endpoint: "admin.messages",
          messages: rows,
          page,
          pages,
          total,
          q,
        });
      })
    )
  );

  router.all(
    "/admin/messages/:itemId(\\d+)/toggle",
    only(["POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const itemId = Number.parseInt(req.params.itemId, 10);
        const result = await db.query(
          "UPDATE messages SET handled = CASE WHEN handled = 0 THEN 1 ELSE 0 END WHERE id = $1",
          [itemId]
        );
        req.flash(
          result.rowCount === 0 ? "error" : "success",
          result.rowCount === 0
            ? "Message not found."
            : "Message status updated."
        );
        return res.redirect("/admin/messages");
      })
    )
  );

  router.all(
    "/admin/messages/:itemId(\\d+)/delete",
    only(["POST"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const itemId = Number.parseInt(req.params.itemId, 10);
        const result = await db.query("DELETE FROM messages WHERE id = $1", [
          itemId,
        ]);
        req.flash(
          result.rowCount === 0 ? "error" : "success",
          result.rowCount === 0 ? "Message not found." : "Message deleted."
        );
        return res.redirect("/admin/messages");
      })
    )
  );

  // -- Reports and exports --------------------------------------------------

  router.all(
    "/admin/export/:file",
    only(["GET"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const file = String(req.params.file || "");
        const kind = file.endsWith(".csv") ? file.slice(0, -4) : "";
        const definition = EXPORTS[kind];
        if (!kind || !definition) {
          return renderError(
            res,
            404,
            "Page Not Found",
            "The page you are looking for does not exist."
          );
        }
        const rows = (await db.query(definition.sql)).rows;
        const csv = toCsv(definition.headers, rows);
        res.setHeader("Content-Type", "text/csv; charset=utf-8");
        res.setHeader(
          "Content-Disposition",
          `attachment; filename="kofdom-${kind}.csv"`
        );
        return res.send(csv);
      })
    )
  );

  router.all(
    "/admin/reports",
    only(["GET"])(
      requireAdmin,
      asyncHandler(async (req, res) => {
        const statusRows = (
          await db.query(
            `SELECT status, COUNT(*) AS count, COALESCE(SUM(amount_pesewas), 0) AS total
             FROM donations GROUP BY status`
          )
        ).rows;
        const statusTotals = {};
        for (const row of statusRows) statusTotals[row.status] = row;
        const statuses = DONATION_STATUSES.map((status) => ({
          status,
          count: statusTotals[status] ? statusTotals[status].count : 0,
          total: statusTotals[status] ? statusTotals[status].total : 0,
        }));

        const monthly = (
          await db.query(
            `SELECT substr(created_at, 1, 7) AS month,
                    COUNT(*) AS pledge_count,
                    COALESCE(SUM(CASE WHEN status = 'Confirmed' THEN amount_pesewas END), 0) AS confirmed_total,
                    COALESCE(SUM(CASE WHEN status = 'Pending' THEN amount_pesewas END), 0) AS pending_total
             FROM donations
             GROUP BY month
             ORDER BY month DESC`
          )
        ).rows;

        const byPurpose = (
          await db.query(
            `SELECT COALESCE(purpose, '(none)') AS purpose,
                    COALESCE(SUM(CASE WHEN status = 'Confirmed' THEN amount_pesewas END), 0) AS confirmed_total,
                    COALESCE(SUM(CASE WHEN status = 'Pending' THEN amount_pesewas END), 0) AS pending_total
             FROM donations
             GROUP BY purpose
             ORDER BY confirmed_total DESC`
          )
        ).rows;

        const byProject = (
          await db.query(
            `SELECT COALESCE(p.name, 'General Fund') AS project_name,
                    COALESCE(p.target_pesewas, 0) AS target_pesewas,
                    COALESCE(SUM(CASE WHEN d.status = 'Confirmed' THEN d.amount_pesewas END), 0) AS confirmed_total
             FROM donations d
             LEFT JOIN projects p ON p.id = d.project_id
             GROUP BY d.project_id, p.name, p.target_pesewas
             ORDER BY confirmed_total DESC`
          )
        ).rows;

        const byMethod = (
          await db.query(
            `SELECT COALESCE(payment_method, '(none)') AS payment_method,
                    COALESCE(SUM(CASE WHEN status = 'Confirmed' THEN amount_pesewas END), 0) AS confirmed_total,
                    COALESCE(SUM(CASE WHEN status = 'Pending' THEN amount_pesewas END), 0) AS pending_total
             FROM donations
             GROUP BY payment_method
             ORDER BY confirmed_total DESC`
          )
        ).rows;

        res.render("admin/reports.html", {
          title: "Reports",
          endpoint: "admin.reports",
          statuses,
          monthly,
          by_purpose: byPurpose,
          by_project: byProject,
          by_method: byMethod,
        });
      })
    )
  );

  return router;
}
