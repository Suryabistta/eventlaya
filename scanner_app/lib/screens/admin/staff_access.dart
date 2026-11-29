import 'package:flutter/material.dart';
import '../../core/bs_date.dart';
import '../../models/event_model.dart';
import '../../ui/ui.dart';
import '../common/pickers.dart';

/// Temporary (event-only) staff, module `temp_staff`. The server ends their
/// access 12 hours after their event ends unless the organizer picks a time
/// (backend apps/accounts/team.py ACCESS_GRACE).
const staffAccessGrace = Duration(hours: 12);

/// When a temporary member's access ends by default for [event].
DateTime? defaultAccessUntil(EventModel? event) => event?.endsAt?.add(staffAccessGrace);

/// "12 Dec, 6:00 PM" (Nepali calendar, like the other date-times in the app).
String accessTimeLabel(DateTime d) => BsDate.format('d MMM, h:mm a', d);

/// Events temporary staff can still be added for: not cancelled, and their
/// access would not already be over.
List<EventModel> eventsForTemporaryStaff(List<EventModel> events, {DateTime? now}) {
  final t = now ?? DateTime.now();
  return sortEventsByPhase(events).where((e) {
    if (e.phaseAt(t) == EventPhase.cancelled) return false;
    final until = defaultAccessUntil(e);
    return until == null || until.isAfter(t);
  }).toList();
}

/// Date, then time; must be in the future. Null when cancelled.
Future<DateTime?> pickAccessEnd(BuildContext context, DateTime? initial) async {
  final now = DateTime.now();
  final start = initial != null && initial.isAfter(now) ? initial : now.add(const Duration(days: 1));
  final picked = await pickDateTime(context, initial: start, firstDate: now, lastDate: DateTime(now.year + 2));
  if (picked == null) return null;
  if (!picked.isAfter(DateTime.now())) {
    if (context.mounted) AppToast.error(context, 'Pick a time in the future.');
    return null;
  }
  return picked;
}

/// Lets the organizer pick one of [events]. Null when dismissed.
Future<EventModel?> pickStaffEvent(BuildContext context, List<EventModel> events, EventModel? selected) {
  return showAppSheet<EventModel>(
    context,
    builder: (ctx) => Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        const SheetHeader(title: 'Which event?', message: 'Their access ends after this event.'),
        if (events.isEmpty)
          const GroupedSurface(
            child: EmptyState(
              icon: Icons.event_busy_outlined,
              title: 'No upcoming events',
              message: 'Pick an end date instead.',
            ),
          )
        else
          Flexible(
            child: SingleChildScrollView(
              child: GroupedSection(
                margin: EdgeInsets.zero,
                children: [
                  for (final e in events)
                    ListRow(
                      title: e.title,
                      subtitle: e.endsAt == null ? null : 'Ends ${accessTimeLabel(e.endsAt!)}',
                      trailing: e.id == selected?.id ? const Icon(Icons.check_rounded, color: AppColors.brand) : null,
                      onTap: () => Navigator.pop(ctx, e),
                    ),
                ],
              ),
            ),
          ),
      ],
    ),
  );
}

/// "Temporary · until 12 Dec, 6:00 PM" / "Access ended", or null for a long-term member.
String? accessSummary({required DateTime? until, required bool ended}) {
  if (ended) return until == null ? 'Access ended' : 'Access ended ${accessTimeLabel(until)}';
  if (until == null) return null;
  return 'Temporary · until ${accessTimeLabel(until)}';
}
