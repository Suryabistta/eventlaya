import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:eventlaya_scanner/attendee/models/stored_pass.dart';
import 'package:eventlaya_scanner/attendee/widgets/attendee_widgets.dart';
import 'package:eventlaya_scanner/models/pass_credit.dart';

/// Account ticket as `GET /api/me/tickets/` sends it, with credits and a gates-open time shown to attendees.
Map<String, dynamic> accountTicket() => {
      'id': 't1',
      'ticket_number': 'TKT-ETF26-0004',
      'qr_token': 'qr-1',
      'attendee_name': 'Sneha Adhikari',
      'status': 'valid',
      'pass_layout': 'vertical',
      'event': {
        'slug': 'fest',
        'title': 'Eastern Tech Fest',
        'location': 'Dharan',
        'start_date': '2026-12-14',
        'start_time': '10:30:00',
        'phase': 'upcoming',
        'status': 'published',
        'pass_gates_open': DateTime(2026, 12, 14, 10).toUtc().toIso8601String(),
        'pass_credits': [
          {'kind': 'organizer', 'label': 'Organised by', 'name': 'BP4 Entertainment', 'logo': null},
          {'kind': 'managed_by', 'label': 'Event managed by', 'name': 'eventlaya', 'logo': null},
          {'kind': 'managed_by', 'label': 'Empty', 'name': '', 'logo': null}, // nothing to show: dropped
        ],
      },
    };

void main() {
  test('credits parse from the server and drop empty ones', () {
    final credits = PassCredit.listFrom(accountTicket()['event']['pass_credits']);
    expect(credits.map((c) => c.name), ['BP4 Entertainment', 'eventlaya']);
    expect(PassCredit.listFrom(null), isEmpty);
  });

  test('a saved pass keeps its credits and gates-open time offline', () {
    final pass = StoredPass.fromAccount(accountTicket());
    final again = StoredPass.fromJson(pass.toJson());
    expect(again.passCredits.map((c) => c.label), ['Organised by', 'Event managed by']);
    expect(again.event.passGatesOpen, DateTime(2026, 12, 14, 10));
  });

  testWidgets('the pass shows Gates open and the credits (names when there is no logo)', (tester) async {
    final pass = StoredPass.fromAccount(accountTicket());
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: SingleChildScrollView(child: passWidget(pass)))));
    expect(find.text('Gates open'), findsOneWidget);
    expect(find.text('10:00 AM'), findsOneWidget); // same day as the event: the time only
    expect(find.text('Organised by'), findsOneWidget);
    expect(find.text('BP4 Entertainment'), findsOneWidget);
    expect(find.text('Event managed by'), findsOneWidget);
    expect(find.text('eventlaya'), findsOneWidget);
  });
}
