import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../providers/modules_provider.dart';
import '../ui/ui.dart';
import 'screens/events_screen.dart';
import 'screens/home_screen.dart';
import 'screens/profile_screen.dart';
import 'screens/tickets_screen.dart';
import 'screens/vendors_screen.dart';
import 'screens/voting_screen.dart';

/// Attendee app: Home · Events · [Voting] · [Vendors] · Profile.
///
/// My tickets opens as a page from Home (and Profile). Opens for
/// signed-out users (browsing needs no account), attendees, and organizers /
/// staff who chose "Switch to attendee view". Voting hides itself when the
/// `contests` module is off, Vendors when `marketplace` is off.
class AttendeeShell extends ConsumerWidget {
  final int initialIndex;
  const AttendeeShell({super.key, this.initialIndex = homeTab});

  static const homeTab = 0, eventsTab = 1;

  /// Index of a tab by name ('voting', 'vendors', 'profile'), given which optional tabs are on.
  static int tabIndex(WidgetRef ref, String tab) {
    final voting = ref.read(moduleEnabledProvider(AppModule.contests));
    final market = ref.read(moduleEnabledProvider(AppModule.marketplace));
    return switch (tab) {
      'home' => homeTab,
      'events' => eventsTab,
      'voting' => 2,
      'vendors' => voting ? 3 : 2,
      _ => 2 + (voting ? 1 : 0) + (market ? 1 : 0), // profile
    };
  }

  /// Switches to [tab] from inside a page (no-op outside the shell).
  static void goTo(BuildContext context, int tab) => ShellScope.maybeOf(context)?.goTo(tab);

  /// Opens [page] on top of the shell. Inside it, [goTo] closes the page first
  /// and then switches tabs (e.g. "Explore events" on an empty Tickets page).
  static Future<T?> open<T>(BuildContext context, Widget page) {
    final scope = ShellScope.maybeOf(context);
    return Navigator.of(context).push<T>(MaterialPageRoute(
      builder: (ctx) => scope == null
          ? page
          : ShellScope(
              index: scope.index,
              goTo: (i) {
                Navigator.of(ctx).pop();
                scope.goTo(i);
              },
              child: page,
            ),
    ));
  }

  static Future<void> openTickets(BuildContext context) => open(context, const TicketsScreen());

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final marketplace = ref.watch(moduleEnabledProvider(AppModule.marketplace));
    final voting = ref.watch(moduleEnabledProvider(AppModule.contests));
    return AdaptiveShell(
      // Rebuild the shell when the tab set changes so indexes stay right.
      key: ValueKey('attendee-shell-$marketplace-$voting'),
      initialIndex: initialIndex,
      tabs: [
        ShellTab(
          item: const TabItem(label: 'Home', icon: Icons.home_outlined, activeIcon: Icons.home_rounded),
          builder: (_, __) => const HomeScreen(),
        ),
        ShellTab(
          item: const TabItem(label: 'Events', icon: Icons.event_outlined, activeIcon: Icons.event_rounded),
          builder: (_, __) => const EventsScreen(),
        ),
        if (voting)
          ShellTab(
            item: const TabItem(label: 'Voting', icon: Icons.how_to_vote_outlined, activeIcon: Icons.how_to_vote_rounded),
            builder: (_, __) => const VotingScreen(),
          ),
        if (marketplace)
          ShellTab(
            item: const TabItem(label: 'Vendors', icon: Icons.storefront_outlined, activeIcon: Icons.storefront_rounded),
            builder: (_, __) => const VendorsScreen(),
          ),
        ShellTab(
          item: const TabItem(
            label: 'Profile',
            icon: Icons.account_circle_outlined,
            activeIcon: Icons.account_circle_rounded,
          ),
          builder: (_, __) => const ProfileScreen(),
        ),
      ],
    );
  }
}
