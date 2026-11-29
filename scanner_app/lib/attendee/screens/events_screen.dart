import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../ui/ui.dart';
import '../models/public_event.dart';
import '../providers/explore_providers.dart';
import '../widgets/attendee_widgets.dart';
import 'event_detail_screen.dart';

/// Events tab: search, type filter, "Happening now" and the upcoming / past
/// list. Works signed out (public API). Home's search box opens this tab with
/// the search field focused ([eventsSearchRequestProvider]).

/// Set by Home's search box: the Events tab focuses its search field once and clears it,
/// so a later visit (or a rebuilt tab after sign-out) doesn't pop the keyboard up.
final eventsSearchRequestProvider = StateProvider<bool>((ref) => false);

/// Pill value for events taking applications (film submissions, pageants) rather than selling tickets.
const _openCalls = '__open_calls';
class EventsScreen extends ConsumerStatefulWidget {
  const EventsScreen({super.key});

  @override
  ConsumerState<EventsScreen> createState() => _EventsScreenState();
}

class _EventsScreenState extends ConsumerState<EventsScreen> {
  final _searchCtrl = TextEditingController();
  final _searchFocus = FocusNode();

  @override
  void initState() {
    super.initState();
    // Opened from Home's search box (the tab is built on first visit): focus straight away.
    if (ref.read(eventsSearchRequestProvider)) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _consumeSearchRequest());
    }
  }

  void _consumeSearchRequest() {
    if (!mounted) return;
    ref.read(eventsSearchRequestProvider.notifier).state = false;
    _searchFocus.requestFocus();
  }
  Timer? _debounce;
  String _search = '';
  String _when = 'upcoming';
  String _category = '';
  /// Quick filter: '' · 'today' · 'weekend' · 'free'
  String _quick = '';
  bool _byPrice = false;

  List<PublicEvent> _applyQuick(List<PublicEvent> list) {
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    var out = switch (_quick) {
      'today' => list.where((e) => e.isLive || e.runsBetween(today, today)).toList(),
      'weekend' => () {
          // The coming Friday–Sunday (or the rest of it, during a weekend)
          final fri = today.weekday == DateTime.saturday || today.weekday == DateTime.sunday
              ? today
              : today.add(Duration(days: (DateTime.friday - today.weekday) % 7));
          final sun = fri.add(Duration(days: (DateTime.sunday - fri.weekday) % 7));
          return list.where((e) => e.runsBetween(fri, sun)).toList();
        }(),
      'free' => list.where((e) => e.lowestPrice == 0).toList(),
      _ => list,
    };
    if (_byPrice) out = [...out]..sort((a, b) => a.lowestPrice.compareTo(b.lowestPrice));
    return out;
  }

  ({String when, String search}) get _query => (when: _when, search: _search);

  @override
  void dispose() {
    _debounce?.cancel();
    _searchCtrl.dispose();
    _searchFocus.dispose();
    super.dispose();
  }

  void _onSearchChanged(String v) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 400), () {
      if (mounted && v.trim() != _search) setState(() => _search = v.trim());
    });
  }

  Future<void> _refresh() async {
    ref.invalidate(publicEventsProvider(_query));
    ref.invalidate(eventTypesProvider);
    try {
      await ref.read(publicEventsProvider(_query).future);
    } catch (_) {
      // Shown by the error state.
    }
  }

  void _open(PublicEvent e) {
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => EventDetailScreen(slug: e.slug, preview: e)));
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(eventsSearchRequestProvider, (_, requested) {
      if (requested) Future.microtask(_consumeSearchRequest);
    });
    final async = ref.watch(publicEventsProvider(_query));
    final all = async.valueOrNull ?? const <PublicEvent>[];
    // Superadmin's event types; until they load (or offline), the types found in the list
    final types = ref.watch(eventTypesProvider).valueOrNull ??
        [
          for (final c in {for (final e in all) if (e.category != null && e.category != 'other') e.category!})
            EventType(c, EventCategories.label(c)),
        ];
    final filtered = _applyQuick(_category.isEmpty
        ? all
        : all.where((e) => _category == _openCalls ? e.isOpenCall : e.category == _category).toList());
    final live = _when == 'upcoming' ? filtered.where((e) => e.isLive).toList() : const <PublicEvent>[];
    final rest = _when == 'upcoming' ? filtered.where((e) => !e.isLive).toList() : filtered;
    final bottomPad = MediaQuery.paddingOf(context).bottom;
    final topPad = MediaQuery.paddingOf(context).top;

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
            onRefresh: _refresh,
            child: CustomScrollView(
              physics: const AlwaysScrollableScrollPhysics(parent: BouncingScrollPhysics()),
              keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
              slivers: [
                SliverToBoxAdapter(
                  child: Padding(
                    padding: EdgeInsets.fromLTRB(gutter, topPad + 14, gutter, 8),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text('Events', style: AppType.heading(30, weight: FontWeight.w800)),
                      const SizedBox(height: 14),
                      AppSearchField(
                        controller: _searchCtrl,
                        focusNode: _searchFocus,
                        onChanged: _onSearchChanged,
                        onClear: () => setState(() => _search = ''),
                        hint: 'Search events, places, organizers…',
                      ),
                    ]),
                  ),
                ),
                SliverToBoxAdapter(
                  child: FilterPills<String>(
                    padding: EdgeInsets.symmetric(horizontal: gutter),
                    segments: [
                      const Segment('', 'All'),
                      const Segment(_openCalls, 'Open calls', icon: Icons.campaign_rounded),
                      for (final t in types) Segment(t.slug, t.name, icon: categoryIcon('${t.slug} ${t.name}')),
                    ],
                    selected: _category,
                    onChanged: (v) => setState(() => _category = v),
                  ),
                ),
                padded(SliverToBoxAdapter(
                  child: Padding(
                    padding: const EdgeInsets.only(top: 14),
                    child: SegmentedControl<String>(
                      segments: const [Segment('upcoming', 'Upcoming'), Segment('past', 'Past')],
                      selected: _when,
                      onChanged: (v) => setState(() {
                        _when = v;
                        _category = '';
                        _quick = '';
                      }),
                    ),
                  ),
                )),
                SliverToBoxAdapter(
                  child: Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Row(children: [
                      Expanded(
                        child: FilterPills<String>(
                          padding: EdgeInsets.only(left: gutter),
                          segments: [
                            const Segment('', 'Any time'),
                            if (_when == 'upcoming') ...const [
                              Segment('today', 'Today', icon: Icons.today_rounded),
                              Segment('weekend', 'This weekend', icon: Icons.weekend_rounded),
                            ],
                            const Segment('free', 'Free', icon: Icons.money_off_rounded),
                          ],
                          selected: _quick,
                          onChanged: (v) {
                            HapticFeedback.selectionClick();
                            setState(() => _quick = v);
                          },
                        ),
                      ),
                      Padding(
                        padding: EdgeInsets.only(left: 4, right: gutter - 8),
                        child: IconButton(
                          tooltip: _byPrice ? 'Sorted by price · tap for date' : 'Sorted by date · tap for price',
                          onPressed: () {
                            HapticFeedback.selectionClick();
                            setState(() => _byPrice = !_byPrice);
                          },
                          icon: Icon(_byPrice ? Icons.sell_outlined : Icons.schedule_rounded,
                              color: _byPrice ? AppColors.brand : AppColors.ink600),
                        ),
                      ),
                    ]),
                  ),
                ),
                if (async.isLoading && all.isEmpty)
                  padded(SliverToBoxAdapter(
                    child: Padding(
                      padding: const EdgeInsets.only(top: 20),
                      child: AppShimmer(
                        child: Column(children: [
                          for (var i = 0; i < 3; i++) ...[
                            const ShimmerBox(height: 230, radius: AppRadius.xl),
                            const SizedBox(height: 16),
                          ],
                        ]),
                      ),
                    ),
                  ))
                else if (async.hasError && all.isEmpty)
                  padded(SliverFillRemaining(
                    hasScrollBody: false,
                    child: AsyncErrorView(
                      title: "Couldn't load events",
                      error: async.error!,
                      onRetry: () => ref.invalidate(publicEventsProvider(_query)),
                    ),
                  ))
                else if (filtered.isEmpty)
                  padded(SliverFillRemaining(
                    hasScrollBody: false,
                    child: EmptyState(
                      icon: _search.isNotEmpty ? Icons.search_off_rounded : Icons.event_available_outlined,
                      title: _search.isNotEmpty
                          ? 'No events match "$_search"'
                          : _quick.isNotEmpty
                              ? (_quick == 'today' ? 'Nothing on today' : _quick == 'weekend' ? 'Nothing on this weekend' : 'No free events right now')
                          : _category.isNotEmpty
                              ? 'No ${_when == 'past' ? 'past' : 'upcoming'} events of this type'
                              : (_when == 'past' ? 'No past events' : 'No upcoming events yet'),
                      message: _search.isNotEmpty
                          ? 'Try another name, place or organizer.'
                          : 'New events show up here as organizers publish them. Pull down to refresh.',
                      actionLabel: _search.isNotEmpty
                          ? 'Clear search'
                          : (_category.isNotEmpty || _quick.isNotEmpty ? 'Show all events' : 'Refresh'),
                      actionIcon: _search.isNotEmpty ? Icons.close_rounded : Icons.refresh_rounded,
                      onAction: () {
                        if (_search.isNotEmpty) {
                          _searchCtrl.clear();
                          setState(() => _search = '');
                        } else if (_category.isNotEmpty || _quick.isNotEmpty) {
                          setState(() {
                            _category = '';
                            _quick = '';
                          });
                        } else {
                          _refresh();
                        }
                      },
                    ),
                  ))
                else ...[
                  if (live.isNotEmpty) ...[
                    padded(const SliverToBoxAdapter(
                      child: Padding(
                        padding: EdgeInsets.only(top: 20),
                        child: SectionTitle('Happening now'),
                      ),
                    )),
                    SliverToBoxAdapter(
                      child: SizedBox(
                        height: 170,
                        child: ListView.separated(
                          scrollDirection: Axis.horizontal,
                          padding: EdgeInsets.symmetric(horizontal: gutter),
                          itemCount: live.length,
                          separatorBuilder: (_, __) => const SizedBox(width: 12),
                          itemBuilder: (_, i) => LiveEventTile(event: live[i], onTap: () => _open(live[i])),
                        ),
                      ),
                    ),
                  ],
                  if (rest.isNotEmpty) ...[
                    padded(SliverToBoxAdapter(
                      child: Padding(
                        padding: const EdgeInsets.only(top: 20),
                        child: SectionTitle(_when == 'past' ? 'Past events' : 'Upcoming'),
                      ),
                    )),
                    padded(SliverList.builder(
                      itemCount: rest.length,
                      itemBuilder: (_, i) => EventCard(event: rest[i], onTap: () => _open(rest[i])),
                    )),
                  ],
                ],
                SliverToBoxAdapter(child: SizedBox(height: bottomPad + 24)),
              ],
            ),
          );
        }),
      ),
    );
  }
}
