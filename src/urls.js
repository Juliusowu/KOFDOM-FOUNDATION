/**
 * Named route map used by templates and redirects. Template calls use the
 * Flask-style signature url_for('public.donate', project_id=5); Nunjucks
 * passes keyword arguments as a trailing object with __keywords: true.
 */

function extractKwargs(args) {
  const last = args[args.length - 1];
  if (
    last &&
    typeof last === "object" &&
    !Array.isArray(last) &&
    last.__keywords === true
  ) {
    return last;
  }
  return null;
}

function withQuery(path, kwargs) {
  if (!kwargs) return path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(kwargs)) {
    if (key === "__keywords" || value === null || value === undefined) continue;
    if (value === false) continue;
    params.set(key, String(value));
  }
  const query = params.toString();
  return query ? `${path}?${query}` : path;
}

export function urlFor(name, ...args) {
  const kwargs = extractKwargs(args);
  const ids = kwargs ? [] : args;

  switch (name) {
    case "static": {
      const filename = kwargs ? kwargs.filename : ids[0];
      return `/static/${filename}`;
    }
    case "public.home":
      return "/";
    case "public.about":
      return "/about";
    case "public.projects":
      return "/projects";
    case "public.events":
      return "/events";
    case "public.donate":
      return withQuery("/donate", kwargs);
    case "public.volunteer":
      return "/volunteer";
    case "public.contact":
      return "/contact";
    case "public.paystack_callback":
      return "/payments/paystack/callback";
    case "public.paystack_pay":
      return "/donate/pay";
    case "public.robots":
      return "/robots.txt";
    case "public.sitemap":
      return "/sitemap.xml";

    case "admin.login":
      return "/admin/login";
    case "admin.logout":
      return "/admin/logout";
    case "admin.dashboard":
      return "/admin";
    case "admin.password":
      return "/admin/password";
    case "admin.donations":
      return withQuery("/admin/donations", kwargs);
    case "admin.confirm_donation":
      return `/admin/donations/${kwargs ? kwargs.donation_id : ids[0]}/confirm`;
    case "admin.reject_donation":
      return `/admin/donations/${kwargs ? kwargs.donation_id : ids[0]}/reject`;
    case "admin.delete_donation":
      return `/admin/donations/${kwargs ? kwargs.donation_id : ids[0]}/delete`;
    case "admin.beneficiaries":
      return "/admin/beneficiaries";
    case "admin.edit_beneficiary":
      return `/admin/beneficiaries/${kwargs ? kwargs.item_id : ids[0]}/edit`;
    case "admin.delete_beneficiary":
      return `/admin/beneficiaries/${kwargs ? kwargs.item_id : ids[0]}/delete`;
    case "admin.volunteers":
      return "/admin/volunteers";
    case "admin.edit_volunteer":
      return `/admin/volunteers/${kwargs ? kwargs.item_id : ids[0]}/edit`;
    case "admin.delete_volunteer":
      return `/admin/volunteers/${kwargs ? kwargs.item_id : ids[0]}/delete`;
    case "admin.projects":
      return "/admin/projects";
    case "admin.edit_project":
      return `/admin/projects/${kwargs ? kwargs.item_id : ids[0]}/edit`;
    case "admin.delete_project":
      return `/admin/projects/${kwargs ? kwargs.item_id : ids[0]}/delete`;
    case "admin.events":
      return "/admin/events";
    case "admin.edit_event":
      return `/admin/events/${kwargs ? kwargs.item_id : ids[0]}/edit`;
    case "admin.delete_event":
      return `/admin/events/${kwargs ? kwargs.item_id : ids[0]}/delete`;
    case "admin.messages":
      return "/admin/messages";
    case "admin.toggle_message":
      return `/admin/messages/${kwargs ? kwargs.item_id : ids[0]}/toggle`;
    case "admin.delete_message":
      return `/admin/messages/${kwargs ? kwargs.item_id : ids[0]}/delete`;
    case "admin.reports":
      return "/admin/reports";
    case "admin.export_csv":
      return `/admin/export/${kwargs ? kwargs.kind : ids[0]}.csv`;
    default:
      throw new Error(`Unknown route name: ${name}`);
  }
}
