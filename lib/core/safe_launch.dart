/// Schemes the app is willing to hand to the OS URL launcher.
///
/// Content rendered in the app (site updates, promotions, shared links) is
/// authored by staff or arrives from the backend, so a bare `hasScheme` check
/// is not enough: it also accepts `javascript:`, `data:` and `file:`, which the
/// web build would execute and the mobile builds would forward to another app.
const Set<String> _allowedSchemes = {'http', 'https', 'tel', 'mailto'};

/// Returns [raw] as a [Uri] only when it is absolute and uses an allowed
/// scheme. Returns null for anything else, including unparseable input.
Uri? safeLaunchUri(String? raw) {
  final value = raw?.trim();
  if (value == null || value.isEmpty) return null;
  final uri = Uri.tryParse(value);
  if (uri == null || !uri.hasScheme) return null;
  final scheme = uri.scheme.toLowerCase();
  if (!_allowedSchemes.contains(scheme)) return null;
  // An http(s) URL without a host would open an empty page.
  if ((scheme == 'http' || scheme == 'https') && uri.host.isEmpty) return null;
  return uri;
}
