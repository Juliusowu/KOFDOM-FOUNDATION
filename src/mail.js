/**
 * Optional SMTP email notifications.
 *
 * When MAIL_ENABLED is false (the default) messages are logged instead of
 * sent, so the site works out of the box without an SMTP server. Failures
 * never break a user request.
 */

import nodemailer from "nodemailer";

export const mailTransport = {
  createTransport: (options) => nodemailer.createTransport(options),
};

export async function sendEmail(config, logger, toAddress, subject, body) {
  if (!toAddress) return false;

  if (!config.mailEnabled) {
    logger?.info?.(
      `MAIL_ENABLED is off; skipping email to ${toAddress} with subject ${JSON.stringify(subject)}`
    );
    return false;
  }

  const host = config.smtpHost;
  if (!host) {
    logger?.warn?.("MAIL_ENABLED is on but SMTP_HOST is not configured.");
    return false;
  }

  const options = {
    host,
    port: Number(config.smtpPort) || 587,
    secure: false,
    requireTLS: Boolean(config.smtpUseTls),
    ignoreTLS: !config.smtpUseTls,
    connectionTimeout: 10000,
    greetingTimeout: 10000,
    socketTimeout: 15000,
  };
  if (config.smtpUser) {
    options.auth = { user: config.smtpUser, pass: config.smtpPassword || "" };
  }

  try {
    const transport = mailTransport.createTransport(options);
    await transport.sendMail({
      from: config.mailFrom || "no-reply@kofdomfoundation.org",
      to: toAddress,
      subject,
      text: body,
    });
    return true;
  } catch (error) {
    logger?.error?.(`Failed to send email to ${toAddress}`, error);
    return false;
  }
}
