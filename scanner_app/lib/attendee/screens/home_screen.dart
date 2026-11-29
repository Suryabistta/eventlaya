import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../models/ticket_type_model.dart' show formatRupees;
import '../../providers/auth_provider.dart';
import '../../providers/modules_provider.dart';
import '../../ui/ui.dart';
import '../attendee_shell.dart';
import '../data/favourites.dart' show SavedEventsScreen;
import '../models/marketplace.dart';
import '../models/public_event.dart';
import '../providers/explore_providers.dart';
import '../providers/marketplace_providers.dart';
import '../widgets/attendee_widgets.dart';
import 'event_detail_screen.dart';
import 'events_screen.dart' show eventsSearchRequestProvider;
import 'profile_screen.dart' show openMyInquiries, openSignIn;
import 'vendor_detail_screen.dart';
import 'vendors_screen.dart' show MarketCard;

/// Home tab: greeting and search, featured events, shortcuts (My tickets,
/// Favourites, Inquiries), what's on now, the next few events and trusted vendors.
/// The full list with filters is the Events tab.
class HomeScreen extends ConsumerWidget {
  const HomeScreen({super.key});

  static const _query = (when: 'upcoming', search: '');

  /// Upcoming events shown on Home before "See all".
  static const _upcomingCount = 5;

  void _open(BuildContext context, PublicEvent e) {
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => EventDetailScreen(slug: e.slug, preview: e)));
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(publicEventsProvider(_query));
    final all = async.valueOrNull ?? const <PublicEvent>[];
    final featured = all.where((e) => e.isFeatured && !e.isFull).take(6).toList();
    final live = all.where((e) => e.isLive).toList();
    final upcoming = all.where((e) => !e.isLive).take(_upcomingCount).toList();
    final bottomPad = MediaQuery.paddingOf(context).bottom;
    void seeAll() => AttendeeShell.goTo(context, AttendeeShell.eventsTab);

    Future<void> refresh() async {
      ref.invalidate(publicEventsProvider(_query));
      ref.invalidate(vendorsProvider(''));
      try {
        await ref.read(publicEventsProvider(_query).future);
      } catch (_) {
        // Shown by the error state.
      }
    }

    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle.dark.copyWith(statusBarColor: Colors.transparent),
      child: Scaffold(
        backgroundColor: AppColors.background,
        body: LayoutBuilder(builder: (context, constraints) {
          final gutter = AppScaffold.gutterFor(constraints.maxWidth);
          Widget padded(Widget sliver) =>
              SliverPadding(padding: EdgeInsets.symmetric(horizontal: gutter), sliver: sliver);

          return RefreshIndicator(
            color: AppColors.brand,
            edgeOffset: MediaQuery.paddingOf(context).top,
            onRefresh: refresh,
            child: CustomScrollView(
              physics: const AlwaysScrollableScrollPhysics(parent: BouncingScrollPhysics()),
              slivers: [
                SliverToBoxAdapter(child: _HomeHeader(gutter: gutter)),
                if (featured.isNotEmpty) ...[
                  padded(SliverToBoxAdapter(
                    child: Padding(
                      padding: const EdgeInsets.only(top: 14),
                      child: SectionTitle('Featured events', trailing: SeeAllButton(onPressed: seeAll)),
                    ),
                  )),
                  SliverToBoxAdapter(
                    child: _FeaturedCarousel(events: featured, gutter: gutter, onOpen: (e) => _open(context, e)),
                  ),
                ],
                padded(const SliverToBoxAdapter(
                  child: Padding(padding: EdgeInsets.only(top: 18), child: _QuickActions()),
                )),
                if (live.isNotEmpty) ...[
                  padded(const SliverToBoxAdapter(
                    child: Padding(padding: EdgeInsets.only(top: 20), child: SectionTitle('Happening now')),
                  )),
                  SliverToBoxAdapter(
                    child: SizedBox(
                      height: 170,
                      child: ListView.separated(
                        scrollDirection: Axis.horizontal,
                        padding: EdgeInsets.symmetric(horizontal: gutter),
                        itemCount: live.length,
                        separatorBuilder: (_, __) => const SizedBox(width: 12),
                        itemBuilder: (_, i) => LiveEventTile(event: live[i], onTap: () => _open(context, live[i])),
                      ),
                    ),
                  ),
                ],
                padded(SliverToBoxAdapter(
                  child: Padding(
                    padding: const EdgeInsets.only(top: 20),
                    child: SectionTitle('Upcoming events',
                        trailing: upcoming.isEmpty ? null : SeeAllButton(onPressed: seeAll)),
                  ),
                )),
                if (async.isLoading && all.isEmpty)
                  padded(SliverToBoxAdapter(
                    child: AppShimmer(
                      child: Column(children: [
                        for (var i = 0; i < 2; i++) ...[
                          const ShimmerBox(height: 230, radius: AppRadius.xl),
                          const SizedBox(height: 16),
                        ],
                      ]),
                    ),
                  ))
                else if (async.hasError && all.isEmpty)
                  padded(SliverToBoxAdapter(
                    child: AsyncErrorView(
                      title: "Couldn't load events",
                      error: async.error!,
                      onRetry: () => ref.invalidate(publicEventsProvider(_query)),
                    ),
                  ))
                else if (upcoming.isEmpty)
                  padded(SliverToBoxAdapter(
                    child: EmptyState(
                      icon: Icons.event_available_outlined,
                      title: live.isEmpty ? 'No upcoming events yet' : 'Nothing else coming up yet',
                      message: 'New events show up here as organizers publish them. Pull down to refresh.',
                    ),
                  ))
                else ...[
                  padded(SliverList.builder(
                    itemCount: upcoming.length,
                    itemBuilder: (_, i) => EventCard(event: upcoming[i], onTap: () => _open(context, upcoming[i])),
                  )),
                  if (all.length - live.length > upcoming.length)
                    padded(SliverToBoxAdapter(
                      child: PrimaryButton(
                        label: 'See all events',
                        tone: ButtonTone.neutral,
                        tonal: true,
                        onPressed: seeAll,
                      ),
                    )),
                ],
                SliverToBoxAdapter(child: _TrustedVendors(gutter: gutter)),
                SliverToBoxAdapter(child: SizedBox(height: bottomPad + 24)),
              ],
            ),
          );
        }),
      ),
    );
  }
}

String _greeting() {
  final h = DateTime.now().hour;
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
}

/// White header: logo, greeting, avatar and a search box that opens the Events tab.
class _HomeHeader extends ConsumerStatefulWidget {
  final double gutter;
  const _HomeHeader({required this.gutter});

  @override
  ConsumerState<_HomeHeader> createState() => _HomeHeaderState();
}

class _HomeHeaderState extends ConsumerState<_HomeHeader> {
  final _ctrl = TextEditingController();

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  void _openSearch() {
    ref.read(eventsSearchRequestProvider.notifier).state = true;
    AttendeeShell.goTo(context, AttendeeShell.eventsTab);
  }

  @override
  Widget build(BuildContext context) {
    final gutter = widget.gutter;
    final topPad = MediaQuery.paddingOf(context).top;
    final user = ref.watch(authProvider).user;
    final first = (user?.firstName ?? '').trim();

    return Stack(children: [
      Positioned(top: -90, right: -70, child: _Glow(size: 240, color: AppColors.brand.withValues(alpha: 0.10))),
      Padding(
        padding: EdgeInsets.fromLTRB(gutter, topPad + 14, gutter, 8),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            ClipRRect(borderRadius: BorderRadius.circular(12), child: const LogoMark(size: 42)),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text.rich(
                  TextSpan(children: [
                    TextSpan(text: 'Event', style: AppType.heading(24, weight: FontWeight.w800)),
                    TextSpan(text: 'laya', style: AppType.heading(24, weight: FontWeight.w800, color: AppColors.brand)),
                  ]),
                ),
                const SizedBox(height: 2),
                Text(first.isEmpty ? '${_greeting()} 👋' : '${_greeting()}, $first 👋',
                    maxLines: 1, overflow: TextOverflow.ellipsis, style: AppType.body(14, color: AppColors.ink600)),
              ]),
            ),
            Semantics(
              button: true,
              label: user == null ? 'Sign in' : 'Profile',
              child: InkWell(
                customBorder: const CircleBorder(),
                onTap: () => AttendeeShell.goTo(context, AttendeeShell.tabIndex(ref, 'profile')),
                child: Container(
                  width: 46,
                  height: 46,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: user == null ? AppColors.surface : AppColors.brandTint,
                    border: Border.all(color: Colors.white, width: 2),
                    boxShadow: softShadow,
                  ),
                  child: user == null
                      ? const Icon(Icons.person_outline_rounded, color: AppColors.ink700)
                      : Text(InitialsAvatar.initialsOf(user.fullName),
                          style: AppType.body(15, weight: FontWeight.w700, color: AppColors.brand)),
                ),
              ),
            ),
          ]),
          const SizedBox(height: 18),
          AppSearchField(
            controller: _ctrl,
            onChanged: (_) {},
            readOnly: true,
            onTap: _openSearch,
            hint: 'Search events, places, organizers…',
          ),
        ]),
      ),
    ]);
  }
}

/// Auto-advancing carousel of featured events with page dots.
class _FeaturedCarousel extends StatefulWidget {
  final List<PublicEvent> events;
  final double gutter;
  final ValueChanged<PublicEvent> onOpen;
  const _FeaturedCarousel({required this.events, required this.gutter, required this.onOpen});

  @override
  State<_FeaturedCarousel> createState() => _FeaturedCarouselState();
}

class _FeaturedCarouselState extends State<_FeaturedCarousel> {
  late final PageController _ctrl = PageController(viewportFraction: 1);
  Timer? _timer;
  int _page = 0;

  @override
  void initState() {
    super.initState();
    _timer = Timer.periodic(const Duration(seconds: 5), (_) {
      if (!mounted || !_ctrl.hasClients || widget.events.length < 2) return;
      final next = (_page + 1) % widget.events.length;
      _ctrl.animateToPage(next, duration: const Duration(milliseconds: 550), curve: Curves.easeInOutCubic);
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final n = widget.events.length;
    return Column(children: [
      SizedBox(
        height: 214,
        child: PageView.builder(
          controller: _ctrl,
          itemCount: n,
          onPageChanged: (i) => setState(() => _page = i),
          itemBuilder: (_, i) => Padding(
            padding: EdgeInsets.fromLTRB(widget.gutter, 4, widget.gutter, 14),
            child: FeaturedEventCard(event: widget.events[i], onTap: () => widget.onOpen(widget.events[i])),
          ),
        ),
      ),
      if (n > 1)
        Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          for (var i = 0; i < n; i++)
            AnimatedContainer(
              duration: const Duration(milliseconds: 250),
              margin: const EdgeInsets.symmetric(horizontal: 3),
              width: i == _page ? 22 : 8,
              height: 8,
              decoration: BoxDecoration(
                color: i == _page ? AppColors.brand : AppColors.ink300,
                borderRadius: BorderRadius.circular(99),
              ),
            ),
        ]),
    ]);
  }
}

/// Shortcut tiles: My tickets · Favourites · Inquiries (each only while its module is on).
/// Favourites and Inquiries need an account: signed out, they ask to sign in first.
class _QuickActions extends ConsumerWidget {
  const _QuickActions();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final favourites = ref.watch(moduleEnabledProvider(AppModule.favourites));
    final inquiries = ref.watch(moduleEnabledProvider(AppModule.marketplace));

    Future<void> withAccount(Future<void> Function() open) async {
      if (ref.read(authProvider).user == null && !await openSignIn(context)) return;
      if (context.mounted) await open();
    }

    final tiles = <(IconData, String, VoidCallback)>[
      (Icons.confirmation_number_outlined, 'My tickets', () => AttendeeShell.openTickets(context)),
      if (favourites)
        (
          Icons.favorite_border_rounded,
          'Favourites',
          () => withAccount(() => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const SavedEventsScreen()))),
        ),
      if (inquiries) (Icons.forum_outlined, 'Inquiries', () => withAccount(() => openMyInquiries(context))),
    ];
    return Row(children: [
      for (var i = 0; i < tiles.length; i++) ...[
        if (i > 0) const SizedBox(width: 10),
        Expanded(child: _QuickTile(icon: tiles[i].$1, label: tiles[i].$2, onTap: tiles[i].$3)),
      ],
    ]);
  }
}

class _QuickTile extends StatelessWidget {
  final IconData icon;
  final String label;
  final VoidCallback onTap;
  const _QuickTile({required this.icon, required this.label, required this.onTap});

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(borderRadius: BorderRadius.circular(AppRadius.lg), boxShadow: softShadow),
      child: Material(
        color: AppColors.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 14, horizontal: 4),
            child: Column(children: [
              Container(
                width: 42,
                height: 42,
                decoration: const BoxDecoration(color: AppColors.brandTint, shape: BoxShape.circle),
                child: Icon(icon, color: AppColors.brand, size: 22),
              ),
              const SizedBox(height: 8),
              Text(label,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: AppType.body(12.5, weight: FontWeight.w600, color: AppColors.ink800)),
            ]),
          ),
        ),
      ),
    );
  }
}

/// "Our trusted vendors": verified / featured marketplace vendors (hidden when the module is off or none).
class _TrustedVendors extends ConsumerWidget {
  final double gutter;
  const _TrustedVendors({required this.gutter});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (!ref.watch(moduleEnabledProvider(AppModule.marketplace))) return const SizedBox.shrink();
    final all = ref.watch(vendorsProvider('')).valueOrNull ?? const [];
    if (all.isEmpty) return const SizedBox.shrink();
    int score(Vendor v) => (v.isFeatured ? 2 : 0) + (v.isVerified ? 1 : 0);
    final list = [...all]..sort((a, b) => score(b).compareTo(score(a)));
    final shown = list.take(8).toList();
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Padding(
        padding: EdgeInsets.fromLTRB(gutter, 18, gutter, 0),
        child: SectionTitle('Our trusted vendors',
            trailing: SeeAllButton(onPressed: () => AttendeeShell.goTo(context, AttendeeShell.tabIndex(ref, 'vendors')))),
      ),
      SizedBox(
        height: MarketCard.extent + 16,
        child: ListView.separated(
          scrollDirection: Axis.horizontal,
          padding: EdgeInsets.fromLTRB(gutter, 0, gutter, 16),
          clipBehavior: Clip.none,
          itemCount: shown.length,
          separatorBuilder: (_, __) => const SizedBox(width: 12),
          itemBuilder: (context, i) {
            final v = shown[i];
            return SizedBox(
              width: 176,
              child: MarketCard(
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
              ),
            );
          },
        ),
      ),
    ]);
  }
}

class _Glow extends StatelessWidget {
  final double size;
  final Color color;
  const _Glow({required this.size, required this.color});

  @override
  Widget build(BuildContext context) {
    return IgnorePointer(
      child: Container(
        width: size,
        height: size,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          gradient: RadialGradient(colors: [color, color.withValues(alpha: 0)]),
        ),
      ),
    );
  }
}
