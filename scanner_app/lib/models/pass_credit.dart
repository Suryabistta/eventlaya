import '../core/media_url.dart';

/// "Organised by BP4 Entertainment" / "Managed by eventlaya" at the bottom of a pass (module pass_credits).
/// The server sends [logoUrl] null for the text style (and when there is no logo): the pass shows [name].
class PassCredit {
  final String kind;
  final String label;
  final String name;
  final String? logoUrl;

  const PassCredit({required this.kind, required this.label, required this.name, this.logoUrl});

  factory PassCredit.fromJson(Map<String, dynamic> j) => PassCredit(
        kind: j['kind']?.toString() ?? '',
        label: j['label']?.toString() ?? '',
        name: j['name']?.toString() ?? '',
        logoUrl: mediaUrl(j['logo']),
      );

  Map<String, dynamic> toJson() => {'kind': kind, 'label': label, 'name': name, 'logo': logoUrl};

  /// The server's `pass_credits` list; [] for anything else. Credits with nothing to show are dropped.
  static List<PassCredit> listFrom(Object? raw) {
    if (raw is! List) return const [];
    return [
      for (final c in raw)
        if (c is Map) PassCredit.fromJson(Map<String, dynamic>.from(c)),
    ].where((c) => c.label.isNotEmpty && (c.name.isNotEmpty || c.logoUrl != null)).toList();
  }
}
