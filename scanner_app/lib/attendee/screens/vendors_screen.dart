import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../models/ticket_type_model.dart';
import '../../ui/ui.dart';
import '../models/marketplace.dart';
import '../providers/marketplace_providers.dart';
import '../widgets/attendee_widgets.dart';
import 'vendor_detail_screen.dart';
import 'venue_detail_screen.dart';

/// Marketplace browsing, one list like the website: All · Venues · each
/// vendor category. "All" mixes venues and vendors (featured first); Venues
/// adds a venue-type row.
class VendorsScreen extends ConsumerStatefulWidget {
  const VendorsScreen({super.key});

  @override
  ConsumerState<VendorsScreen> createState() => _VendorsScreenState();
}

class _VendorsScreenState extends ConsumerState<VendorsScreen> {
  static const _venuesChip = '__venues';

  /// '' = all, [_venuesChip], or a vendor category slug.
  String _chip = '';

  /// Venue type, only under Venues.
  String _type = '';
  String _search = '';
  String _city = '';
  bool _cheapFirst = false;
  final _searchCtrl = TextEditingController();

  bool get _venuesOnly => _chip == _venuesChip;
  String get _venueQuery => _venuesOnly ? _type : '';

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  /// Cities of everything loaded, for the city picker.
  List<String> get _cities {
    final cities = [
      for (final v in ref.read(venuesProvider(_venueQuery)).valueOrNull ?? const <Venue>[]) v.city,
      for (final v in ref.read(vendorsProvider('')).valueOrNull ?? const <Vendor>[]) v.city,
    ];
    return {for (final c in cities) if (c.trim().isNotEmpty) c.trim()}.toList()..sort();
  }

  static String _cityOf(Object v) => (v is Vendor ? v.city : (v as Venue).city).trim();
  static bool _featured(Object v) => v is Vendor ? v.isFeatured : (v as Venue).isFeatured;
  static String _text(Object v) =>
      v is Vendor ? '${v.businessName} ${v.categoryName} ${v.city}' : '${(v as Venue).name} ${v.typeLabel} ${v.city}';

  /// Public starting price, or infinity (no price goes last).
  static double _price(Object v) {
    final p = v is Vendor ? (v.hidePrice ? 0.0 : v.startingPrice) : (v as Venue).priceFrom;
    return p > 0 ? p : double.infinity;
  }

  Future<void> _pickCity() async {
    final cities = _cities;
    final picked = await showAppSheet<String>(
      context,
      builder: (ctx) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: Text('City', style: AppType.heading(19)),
        ),
        for (final c in ['', ...cities])
          ListTile(
            contentPadding: const EdgeInsets.symmetric(horizontal: 4),
            leading: Icon(c.isEmpty ? Icons.public_rounded : Icons.place_outlined, color: AppColors.brand),
            title: Text(c.isEmpty ? 'All cities' : c, style: AppType.body(15, weight: FontWeight.w500)),
            trailing: c == _city ? const Icon(Icons.check_rounded, color: AppColors.brand) : null,
            onTap: () => Navigator.of(ctx).pop(c),
          ),
      ]),
    );
    if (picked != null && mounted) setState(() => _city = picked);
  }

  Widget _filterBar(double gutter) {
    Widget chip(IconData icon, String label, bool on, VoidCallback onTap, {bool menu = false}) => Material(
          color: on ? AppColors.brandTint : AppColors.surface,
          shape: StadiumBorder(side: BorderSide(color: on ? AppColors.brand : AppColors.ink200)),
          child: InkWell(
            customBorder: const StadiumBorder(),
            onTap: () {
              HapticFeedback.selectionClick();
              onTap();
            },
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              child: Row(mainAxisSize: MainAxisSize.min, children: [
                Icon(icon, size: 16, color: on ? AppColors.brand : AppColors.ink700),
                const SizedBox(width: 6),
                Text(label, style: AppType.body(13, weight: FontWeight.w600, color: on ? AppColors.brand : AppColors.ink700)),
                if (menu) Icon(Icons.expand_more_rounded, size: 18, color: on ? AppColors.brand : AppColors.ink700),
              ]),
            ),
          ),
        );
    return Padding(
      padding: EdgeInsets.fromLTRB(gutter, 2, gutter, 4),
      child: Row(children: [
        chip(Icons.place_outlined, _city.isEmpty ? 'All cities' : _city, _city.isNotEmpty, _pickCity, menu: true),
        const SizedBox(width: 8),
        chip(Icons.sell_outlined, 'Lowest price', _cheapFirst, () => setState(() => _cheapFirst = !_cheapFirst)),
      ]),
    );
  }

  Future<void> _refresh() async {
    ref.invalidate(vendorCategoriesProvider);
    ref.invalidate(vendorsProvider(''));
    ref.invalidate(venuesProvider(_venueQuery));
    try {
      await Future.wait([ref.read(vendorsProvider('').future), ref.read(venuesProvider(_venueQuery).future)]);
    } catch (_) {
      // Shown by the error state.
    }
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      title: 'Vendors',
      compact: true,
      onRefresh: _refresh,
      padded: false,
      slivers: [
        SliverLayoutBuilder(builder: (context, c) {
          final gutter = AppScaffold.gutterFor(c.crossAxisExtent);
          return SliverToBoxAdapter(
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Padding(
                padding: EdgeInsets.fromLTRB(gutter, 0, gutter, 12),
                child: AppSearchField(
                  controller: _searchCtrl,
                  hint: 'Search vendors, venues, cities…',
                  onChanged: (v) => setState(() => _search = v),
                ),
              ),
              _chipRow(gutter),
              if (_venuesOnly) ...[const SizedBox(height: 6), _typePills(gutter)],
              _filterBar(gutter),
              const SizedBox(height: 10),
            ]),
          );
        }),
        SliverLayoutBuilder(builder: (context, c) {
          final gutter = AppScaffold.gutterFor(c.crossAxisExtent);
          return SliverPadding(
            padding: EdgeInsets.symmetric(horizontal: gutter),
            sliver: _list(),
          );
        }),
      ],
    );
  }

  /// All · Venues · each vendor category that has vendors.
  Widget _chipRow(double gutter) {
    final cats = ref.watch(vendorCategoriesProvider).valueOrNull ?? const <VendorCategory>[];
    return FilterPills<String>(
      padding: EdgeInsets.symmetric(horizontal: gutter),
      segments: [
        const Segment('', 'All'),
        const Segment(_venuesChip, 'Venues'),
        for (final c in cats)
          if (c.vendorsCount > 0) Segment(c.slug, c.name),
      ],
      selected: _chip,
      onChanged: (v) => setState(() {
        _chip = v;
        _type = '';
      }),
    );
  }

  Widget _typePills(double gutter) {
    return FilterPills<String>(
      padding: EdgeInsets.symmetric(horizontal: gutter),
      segments: [
        const Segment('', 'All venues'),
        for (final e in Venue.types.entries) Segment(e.key, e.value),
      ],
      selected: _type,
      onChanged: (v) => setState(() => _type = v),
    );
  }

  Widget _noMatch() => SliverToBoxAdapter(
        child: EmptyState(
          icon: Icons.search_off_rounded,
          title: _search.trim().isEmpty ? 'Nothing in $_city yet' : 'Nothing matches "${_search.trim()}"',
          message: 'Try another name, category or city.',
          actionLabel: 'Clear filters',
          actionIcon: Icons.close_rounded,
          onAction: () {
            _searchCtrl.clear();
            setState(() {
              _search = '';
              _city = '';
            });
          },
        ),
      );

  /// Two columns on phones, more on wider screens.
  Widget _grid({required int itemCount, required NullableIndexedWidgetBuilder itemBuilder}) {
    return SliverGrid.builder(
      gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
        maxCrossAxisExtent: 240,
        mainAxisExtent: MarketCard.extent,
        crossAxisSpacing: 12,
        mainAxisSpacing: 14,
      ),
      itemCount: itemCount,
      itemBuilder: itemBuilder,
    );
  }

  Widget _list() {
    final vendorsAsync = ref.watch(vendorsProvider(''));
    final venuesAsync = ref.watch(venuesProvider(_venueQuery));
    final needVendors = !_venuesOnly, needVenues = _chip.isEmpty || _venuesOnly;
    final vendors = vendorsAsync.valueOrNull;
    final venues = venuesAsync.valueOrNull;

    // Wait for what this chip shows; an error only blocks when nothing else loaded.
    final vendorsFailed = needVendors && vendors == null && vendorsAsync.hasError;
    final venuesFailed = needVenues && venues == null && venuesAsync.hasError;
    final waiting = (needVendors && vendors == null && !vendorsFailed) || (needVenues && venues == null && !venuesFailed);
    if (waiting) return const SliverToBoxAdapter(child: LoadingList(rows: 4));
    if ((!needVendors || vendorsFailed) && (!needVenues || venuesFailed)) {
      return SliverToBoxAdapter(
        child: AsyncErrorView(
          title: "Couldn't load vendors",
          error: (vendorsFailed ? vendorsAsync.error : venuesAsync.error)!,
          onRetry: _refresh,
        ),
      );
    }

    final all = <Object>[
      if (needVenues) ...?venues,
      if (needVendors)
        for (final v in vendors ?? const <Vendor>[])
          if (_chip.isEmpty || v.categorySlug == _chip) v,
    ];
    if (all.isEmpty) {
      return SliverToBoxAdapter(
        child: EmptyState(
          icon: _venuesOnly ? Icons.location_city_outlined : Icons.storefront_outlined,
          title: _chip.isEmpty
              ? 'No vendors or venues yet'
              : _venuesOnly
                  ? (_type.isEmpty ? 'No venues yet' : 'No venues of this type')
                  : 'No vendors in this category',
          message: 'Venues, sound, photo, decoration and catering businesses show up here once they are listed.',
          actionLabel: _chip.isEmpty && _type.isEmpty ? null : 'Show all',
          onAction: _chip.isEmpty && _type.isEmpty
              ? null
              : () => setState(() {
                    _chip = '';
                    _type = '';
                  }),
        ),
      );
    }

    final q = _search.trim().toLowerCase();
    final shown = [
      for (final v in all)
        if ((q.isEmpty || _text(v).toLowerCase().contains(q)) && (_city.isEmpty || _cityOf(v) == _city)) v,
    ];
    if (shown.isEmpty) return _noMatch();
    // Featured first, venues and vendors alike (sort is stable, so the server's order stays within each group)
    final indexed = shown.indexed.toList()
      ..sort((a, b) {
        if (_cheapFirst) {
          final byPrice = _price(a.$2).compareTo(_price(b.$2));
          if (byPrice != 0) return byPrice;
        }
        final byFeatured = (_featured(b.$2) ? 1 : 0) - (_featured(a.$2) ? 1 : 0);
        return byFeatured != 0 ? byFeatured : a.$1.compareTo(b.$1);
      });
    final sorted = [for (final e in indexed) e.$2];

    return _grid(
      itemCount: sorted.length,
      itemBuilder: (context, i) {
        final item = sorted[i];
        if (item is Venue) {
          return MarketCard(
            imageUrl: item.images.firstOrNull,
            icon: Icons.location_city_rounded,
            title: item.name,
            subtitle: item.typeLabel,
            city: item.city,
            rating: item.rating,
            reviews: item.reviewCount,
            price: item.priceFrom > 0 ? '${formatRupees(item.priceFrom)}/day' : null,
            verified: item.isVerified,
            featured: item.isFeatured,
            onTap: () => Navigator.of(context).push(
              MaterialPageRoute(builder: (_) => VenueDetailScreen(id: item.id, preview: item)),
            ),
          );
        }
        final v = item as Vendor;
        return MarketCard(
          imageUrl: v.images.firstOrNull,
          icon: vendorCategoryIcon(v.categoryName),
          title: v.businessName,
          subtitle: v.categoryName,
          city: v.city,
          rating: v.rating,
          reviews: v.reviewTotal,
          price: v.startingPrice > 0 && !v.hidePrice ? 'From ${formatRupees(v.startingPrice)}' : null,
          verified: v.isVerified,
          featured: v.isFeatured,
          onTap: () => Navigator.of(context).push(
            MaterialPageRoute(builder: (_) => VendorDetailScreen(id: v.id, preview: v)),
          ),
        );
      },
    );
  }
}

/// Vertical card for vendors and venues: photo, name, category, city, rating, price and a "View" button.
class MarketCard extends StatelessWidget {
  final String? imageUrl;
  final IconData icon;
  final String title;
  final String subtitle;
  final String city;
  final String? detail;
  final double? rating;
  final int reviews;
  final String? price;
  final bool verified;
  final bool featured;
  final VoidCallback onTap;

  /// Height the card needs in a grid.
  static const double extent = 256;

  const MarketCard({
    super.key,
    required this.imageUrl,
    required this.icon,
    required this.title,
    required this.subtitle,
    this.city = '',
    this.detail,
    this.rating,
    this.reviews = 0,
    this.price,
    this.verified = false,
    this.featured = false,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(borderRadius: BorderRadius.circular(AppRadius.lg + 2), boxShadow: softShadow),
      child: Material(
        color: AppColors.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg + 2),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.all(6),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              SizedBox(
                height: 118,
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(AppRadius.md),
                  child: Stack(fit: StackFit.expand, children: [
                    NetImage(url: imageUrl, icon: icon),
                    if (featured) const Positioned(left: 6, top: 6, child: FeaturedBadge()),
                    if (rating != null && rating! > 0)
                      Positioned(
                        right: 6,
                        top: 6,
                        child: Container(
                          padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                          decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(99)),
                          child: Row(mainAxisSize: MainAxisSize.min, children: [
                            const Icon(Icons.star_rounded, size: 14, color: AppColors.marigold),
                            const SizedBox(width: 2),
                            Text(rating!.toStringAsFixed(1),
                                style: AppType.body(12, weight: FontWeight.w700, height: 1.2)),
                          ]),
                        ),
                      ),
                  ]),
                ),
              ),
              Expanded(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(6, 10, 6, 4),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Row(children: [
                      Flexible(
                        child: Text(title, maxLines: 1, overflow: TextOverflow.ellipsis, style: AppType.heading(15.5)),
                      ),
                      if (verified) ...[
                        const SizedBox(width: 4),
                        const Icon(Icons.verified_rounded, size: 15, color: AppColors.verified),
                      ],
                    ]),
                    if (subtitle.isNotEmpty) ...[
                      const SizedBox(height: 2),
                      Text(subtitle, maxLines: 1, overflow: TextOverflow.ellipsis, style: AppType.caption),
                    ],
                    const SizedBox(height: 4),
                    IconLine(icon: Icons.place_outlined, text: city.isEmpty ? '—' : city),
                    const Spacer(),
                    Text(price ?? 'Ask for price',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppType.body(13,
                            weight: FontWeight.w700, color: price == null ? AppColors.ink500 : AppColors.brand)),
                    const SizedBox(height: 6),
                    SizedBox(
                      width: double.infinity,
                      child: PillButton(label: 'View details', onPressed: onTap, dense: true),
                    ),
                  ]),
                ),
              ),
            ]),
          ),
        ),
      ),
    );
  }
}

/// "★ 4.8 (12)" — the average of real reviews (the server falls back to a
/// platform-set rating for listings without reviews).
class RatingLabel extends StatelessWidget {
  final double rating;
  final int reviews;
  const RatingLabel({super.key, required this.rating, this.reviews = 0});

  @override
  Widget build(BuildContext context) {
    return Row(mainAxisSize: MainAxisSize.min, children: [
      const Icon(Icons.star_rounded, size: 16, color: AppColors.marigold),
      const SizedBox(width: 2),
      Text(rating.toStringAsFixed(1), style: AppType.body(13, weight: FontWeight.w600)),
      if (reviews > 0) Text(' ($reviews)', style: AppType.caption),
    ]);
  }
}
