import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:dio/dio.dart';
import '../../core/api_client.dart';
import '../../models/event_model.dart';
import '../../models/gate_model.dart';
import '../../models/team_member.dart';
import '../../providers/auth_provider.dart';
import '../../providers/event_provider.dart';
import '../../providers/modules_provider.dart';
import '../../ui/ui.dart';
import '../common/event_phase.dart';
import '../common/pickers.dart';
import 'broadcast_sheet.dart';
import 'staff_access.dart';
import 'staff_credentials_sheet.dart';
import 'team_screen.dart' show fetchTeamMembers;

const _setUpGatesMessage = 'Set up gates on the web dashboard (Gates & staff).';

/// Gate staff for the current event, grouped by gate.
class StaffScreen extends ConsumerStatefulWidget {
  const StaffScreen({super.key});

  @override
  ConsumerState<StaffScreen> createState() => _StaffScreenState();
}

class _StaffScreenState extends ConsumerState<StaffScreen> {
  final _api = ApiClient();
  List<Map<String, dynamic>> _assignments = [];
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _loadAssignments();
  }

  Future<void> _loadAssignments() async {
    final eventId = ref.read(eventProvider).currentEvent?.id;
    if (eventId == null) {
      setState(() => _loading = false);
      return;
    }
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final resp = await _api.get(
        '/api/events/staff-assign/',
        queryParameters: {'event_id': eventId},
      );
      final data = resp.data;
      final list = (data is List) ? data : [];
      if (mounted) setState(() => _assignments = List<Map<String, dynamic>>.from(list));
    } on DioException catch (e) {
      if (mounted) setState(() => _error = _api.errorMessage(e));
    } catch (e) {
      if (mounted) setState(() => _error = 'Something went wrong: $e');
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _refresh() async {
    final eventId = ref.read(eventProvider).currentEvent?.id;
    if (eventId != null) ref.invalidate(gatesProvider(eventId));
    await _loadAssignments();
  }

  // ------------------------------------------------------------ gates open

  /// "Gates open": when scanning starts. Default (null) = 00:00 the day before the event.
  Future<void> _saveGatesOpen(EventModel event, DateTime? at) async {
    try {
      final resp = await _api.patch('/api/events/${event.id}/', data: {
        'gates_open_at': at?.toUtc().toIso8601String(),
      });
      if (resp.data is Map) {
        ref.read(eventProvider.notifier).refreshEvent(EventModel.fromJson(Map<String, dynamic>.from(resp.data as Map)));
      }
      ref.invalidate(eventsProvider);
      if (mounted) {
        AppToast.success(context, at == null ? 'Gates open the day before the event' : 'Gates open at ${gatesOpenLabel(at)}');
      }
    } on DioException catch (e) {
      if (mounted) AppToast.error(context, _api.errorMessage(e));
    }
  }

  Future<void> _pickGatesOpen(EventModel event) async {
    final now = DateTime.now();
    var initial = event.gatesOpenAt ?? event.scanOpensAt ?? event.startsAt ?? now;
    final last = event.endsAt ?? DateTime(now.year + 2);
    if (initial.isBefore(now)) initial = now;
    if (initial.isAfter(last)) initial = last;
    final at = await pickDateTime(context, initial: initial, firstDate: now, lastDate: last);
    if (at == null || !mounted) return;
    await _saveGatesOpen(event, at);
  }

  Future<void> _openGatesOpen(EventModel event) async {
    if (event.gatesOpenAt == null) return _pickGatesOpen(event);
    final choice = await showAppSheet<String>(
      context,
      builder: (ctx) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          SheetHeader(title: 'Gates open', message: 'Now ${gatesOpenLabel(event.gatesOpenAt!)}. Scans before then are refused.'),
          SheetAction(icon: Icons.schedule_rounded, label: 'Change time', onTap: () => Navigator.pop(ctx, 'change')),
          SheetAction(
            icon: Icons.restart_alt_rounded,
            label: 'Use default (day before the event)',
            onTap: () => Navigator.pop(ctx, 'default'),
          ),
        ],
      ),
    );
    if (!mounted || choice == null) return;
    if (choice == 'change') return _pickGatesOpen(event);
    await _saveGatesOpen(event, null);
  }

  Widget _gatesOpenSection(EventModel event) {
    final at = event.gatesOpenAt;
    return GroupedSection(
      footer: 'Scans before this time are refused at every gate.',
      children: [
        ListRow(
          leading: const RowIcon(Icons.schedule_rounded, background: AppColors.brand),
          title: 'Gates open',
          value: at == null ? 'Day before the event (default)' : gatesOpenLabel(at),
          chevron: true,
          onTap: () => _openGatesOpen(event),
        ),
      ],
    );
  }

  Future<void> _openAssignSheet() async {
    final event = ref.read(eventProvider).currentEvent;
    if (event == null) {
      AppToast.error(context, 'Pick an event first');
      return;
    }
    final emailCtrl = TextEditingController();
    final nameCtrl = TextEditingController();
    GateModel? gate;
    var assigning = false;
    // New people (module temp_staff): only for this event (default), or a long-term team member
    final tempOn = ref.read(moduleEnabledProvider(AppModule.tempStaff));
    var eventOnly = true;
    // Existing team members, offered as quick picks for the email / mobile field.
    final teamFuture = fetchTeamMembers(_api).catchError((_) => <TeamMember>[]);
    List<TeamMember> team = const [];

    await showAppSheet<void>(
      context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setSheet) {
          return Consumer(builder: (ctx, ref, _) {
            final gates = ref.watch(gatesProvider(event.id));
            final legacy = gates.maybeWhen(data: (g) => g == null, orElse: () => false);
            final noGates = gates.maybeWhen(data: (g) => g != null && g.isEmpty, orElse: () => false);

            final typed = emailCtrl.text.trim().toLowerCase();
            bool isMember(TeamMember m) =>
                typed.isNotEmpty &&
                (m.email.toLowerCase() == typed || m.signInId.toLowerCase() == typed || m.phone == typed);
            // Someone already on the team keeps their access (temporary members are extended by the server)
            final isNew = typed.isNotEmpty && !team.any(isMember);

            Future<void> assign() async {
              final email = emailCtrl.text.trim();
              final isMobile = !email.contains('@');
              if (email.isEmpty || (isMobile && email.replaceAll(RegExp(r'\D'), '').length < 10)) {
                AppToast.error(ctx, 'Enter their mobile number or email');
                return;
              }
              final g = gate;
              if (g == null || g.name.trim().isEmpty || (!legacy && g.id.isEmpty)) {
                AppToast.error(ctx, 'Choose a gate');
                return;
              }
              setSheet(() => assigning = true);
              try {
                final resp = await _api.post('/api/events/staff-assign/', data: {
                  'event_id': event.id,
                  // Email or mobile number: the server tells them apart
                  'staff_email': email,
                  if (nameCtrl.text.trim().isNotEmpty) 'staff_name': nameCtrl.text.trim(),
                  if (g.id.isNotEmpty) 'gate_id': g.id else 'gate_name': g.name.trim(),
                  if (tempOn) 'access': eventOnly ? 'temporary' : 'team',
                });
                final data = resp.data is Map ? resp.data as Map : const {};
                final msg = data['message']?.toString();
                final temp = data['temporary_password']?.toString();
                final signInId = (data['sign_in_id']?.toString().isNotEmpty ?? false) ? data['sign_in_id'].toString() : email;
                if (ctx.mounted) Navigator.pop(ctx);
                _refresh();
                if (!mounted) return;
                if (temp != null && temp.isNotEmpty) {
                  await showStaffCredentialsSheet(
                    context,
                    signInId: signInId,
                    password: temp,
                    name: nameCtrl.text.trim(),
                    title: 'Account created',
                    smsSent: data['sms_sent'] == true,
                    phone: data['staff_phone']?.toString(),
                  );
                } else {
                  AppToast.success(context, msg ?? '$signInId can now scan at ${g.name}');
                }
              } on DioException catch (e) {
                if (ctx.mounted) {
                  setSheet(() => assigning = false);
                  AppToast.error(ctx, _api.errorMessage(e));
                }
              }
            }

            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              mainAxisSize: MainAxisSize.min,
              children: [
                const SheetHeader(
                  title: 'Add gate staff',
                  message: 'They sign in to this app with their own account and scan at the gate you choose.',
                ),
                if (noGates)
                  const GroupedSurface(
                    child: EmptyState(
                      icon: Icons.door_front_door_outlined,
                      title: 'No gates yet',
                      message: _setUpGatesMessage,
                    ),
                  )
                else ...[
                  TextField(
                    controller: emailCtrl,
                    autofocus: true,
                    keyboardType: TextInputType.emailAddress,
                    autocorrect: false,
                    onChanged: (_) => setSheet(() {}),
                    decoration: const InputDecoration(
                      labelText: 'Email or mobile number',
                      hintText: '98XXXXXXXX or staff@example.com',
                      prefixIcon: Icon(Icons.person_outline_rounded),
                    ),
                  ),
                  FutureBuilder<List<TeamMember>>(
                    future: teamFuture,
                    builder: (ctx, snap) {
                      team = snap.data ?? const <TeamMember>[];
                      final picks = team.where((m) => m.isActive && !m.accessEnded).take(8).toList();
                      if (picks.isEmpty) return const SizedBox.shrink();
                      return Padding(
                        padding: const EdgeInsets.only(top: 10),
                        child: Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          children: [
                            for (final m in picks)
                              ChoiceChip(
                                label: Text(m.displayName),
                                avatar: InitialsAvatar(name: m.displayName, size: 22),
                                showCheckmark: false,
                                selected: isMember(m),
                                onSelected: (_) => setSheet(() {
                                  emailCtrl.text = m.signInId;
                                  if (m.displayName != m.signInId) nameCtrl.text = m.displayName;
                                }),
                              ),
                          ],
                        ),
                      );
                    },
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: nameCtrl,
                    textCapitalization: TextCapitalization.words,
                    decoration: const InputDecoration(
                      labelText: 'Name (optional)',
                      prefixIcon: Icon(Icons.person_outline_rounded),
                    ),
                  ),
                  if (tempOn && isNew) ...[
                    const SizedBox(height: 16),
                    SegmentedControl<bool>(
                      segments: const [Segment(true, 'This event only'), Segment(false, 'Team member')],
                      selected: eventOnly,
                      onChanged: (v) => setSheet(() => eventOnly = v),
                    ),
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
                      child: Text(
                        eventOnly
                            ? (defaultAccessUntil(event) == null
                                ? 'Their sign-in stops by itself after this event.'
                                : 'Their sign-in stops by itself at ${accessTimeLabel(defaultAccessUntil(event)!)}. '
                                    'Change it from Team.')
                            : 'They stay on your team for other events until you remove them.',
                        style: AppType.caption,
                      ),
                    ),
                  ],
                  const SizedBox(height: 16),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
                    child: Text('Gate', style: AppType.groupHeader),
                  ),
                  GateList(
                    eventId: event.id,
                    selected: gate,
                    selectedName: gate?.name,
                    onSelected: (g) => setSheet(() => gate = g),
                  ),
                  const SizedBox(height: 20),
                  PrimaryButton(
                    label: 'Add to gate',
                    icon: Icons.person_add_alt_1_rounded,
                    loading: assigning,
                    onPressed: assign,
                  ),
                ],
              ],
            );
          });
        },
      ),
    );
  }

  /// Assignments grouped by the event's gates (in gate order), then any
  /// assignments on closed gates, then unassigned.
  List<Widget> _groups(List<GateModel> gates) {
    String? gateIdOf(Map<String, dynamic> a) =>
        (a['gate'] is Map ? (a['gate'] as Map)['id'] : a['gate_id'])?.toString();

    final widgets = <Widget>[];
    final used = <Map<String, dynamic>>{};
    for (final g in gates) {
      final members = _assignments.where((a) => gateIdOf(a) == g.id).toList();
      used.addAll(members);
      widgets.add(GroupedSection(
        header: g.name,
        headerTrailing: Padding(
          padding: const EdgeInsets.only(right: 8),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            if (g.isVip) ...[const StatusBadge('VIP', tone: Tone.warning, dot: false), const SizedBox(width: 6)],
            StatusBadge(g.kindLabel, dot: false),
          ]),
        ),
        separatorInset: 68,
        children: members.isEmpty
            ? [const ListRow(title: 'No staff yet', subtitle: 'Add someone to scan at this gate.')]
            : [for (final a in members) _staffRow(a)],
      ));
    }
    final rest = _assignments.where((a) => !used.contains(a)).toList();
    final onOtherGate = rest.where((a) => gateIdOf(a) != null).toList();
    final unassigned = rest.where((a) => gateIdOf(a) == null).toList();
    if (onOtherGate.isNotEmpty) {
      widgets.add(GroupedSection(
        header: 'Closed gates',
        separatorInset: 68,
        children: [for (final a in onOtherGate) _staffRow(a, showGate: true)],
      ));
    }
    if (unassigned.isNotEmpty) {
      widgets.add(GroupedSection(
        header: 'Unassigned',
        separatorInset: 68,
        children: [for (final a in unassigned) _staffRow(a)],
      ));
    }
    return widgets;
  }

  Widget _staffRow(Map<String, dynamic> a, {bool showGate = false}) {
    final name = a['staff_name']?.toString();
    final email = a['staff_email']?.toString() ?? '';
    final phone = a['staff_phone']?.toString() ?? '';
    final contact = email.isNotEmpty ? email : phone;
    final gateName = (a['gate'] is Map ? (a['gate'] as Map)['name'] : a['gate_name'])?.toString();
    final until = DateTime.tryParse(a['staff_access_until']?.toString() ?? '')?.toLocal();
    final ended = a['staff_access_ended'] == true;
    final access = until == null && !ended ? null : accessSummary(until: until, ended: ended);
    final title = (name?.isNotEmpty ?? false) ? name! : contact;
    return ListRow(
      leading: InitialsAvatar(name: title),
      title: title,
      subtitleWidget: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          if (contact.isNotEmpty && contact != title)
            Text(contact, style: AppType.rowSubtitle, maxLines: 1, overflow: TextOverflow.ellipsis),
          if (access != null)
            Text(
              access,
              style: AppType.rowSubtitle.copyWith(
                color: ended ? AppColors.danger : AppColors.marigoldDark,
                fontWeight: FontWeight.w600,
              ),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
        ],
      ),
      trailing: showGate && gateName != null ? StatusBadge(gateName, tone: Tone.neutral, dot: false) : null,
    );
  }

  @override
  Widget build(BuildContext context) {
    final event = ref.watch(eventProvider).currentEvent;
    final gatesAsync = event == null ? null : ref.watch(gatesProvider(event.id));
    final gates = gatesAsync?.valueOrNull; // null = legacy server (no per-event gates)
    final legacy = gatesAsync?.hasValue == true && gates == null;
    final noGates = gates != null && gates.isEmpty;
    final isOrganizer = ref.watch(authProvider.select((a) => a.user?.isAdmin ?? false));

    return AppScaffold(
      title: 'Gate staff',
      onRefresh: _refresh,
      actions: [
        AppIconButton(icon: Icons.campaign_outlined, tooltip: 'Message gate staff', onPressed: () => showBroadcastSheet(context)),
        if (!noGates)
          AppIconButton(icon: Icons.person_add_alt_1_rounded, tooltip: 'Add gate staff', onPressed: _openAssignSheet),
      ],
      slivers: [
        if (event != null && isOrganizer) SliverToBoxAdapter(child: _gatesOpenSection(event)),
        if (event == null)
          const SliverFillRemaining(
            hasScrollBody: false,
            child: EmptyState(
              icon: Icons.event_outlined,
              title: 'No event selected',
              message: 'Pick an event on the Home tab first.',
            ),
          )
        else if ((_error != null && _assignments.isEmpty) || gatesAsync?.hasError == true)
          SliverFillRemaining(
            hasScrollBody: false,
            child: ErrorState(
              title: "Couldn't load staff",
              message: _error ?? gatesAsync!.error.toString(),
              onRetry: _refresh,
            ),
          )
        else if ((_loading && _assignments.isEmpty) || gatesAsync?.isLoading == true && gates == null && !legacy)
          const SliverToBoxAdapter(child: LoadingList(rows: 4))
        else if (noGates)
          const SliverFillRemaining(
            hasScrollBody: false,
            child: EmptyState(
              icon: Icons.door_front_door_outlined,
              title: 'No gates yet',
              message: _setUpGatesMessage,
            ),
          )
        else if (gates != null)
          SliverToBoxAdapter(child: Column(children: _groups(gates)))
        else if (_assignments.isEmpty)
          SliverFillRemaining(
            hasScrollBody: false,
            child: EmptyState(
              icon: Icons.badge_outlined,
              title: 'No gate staff yet',
              message: 'Add the people who will scan passes at your gates.',
              actionLabel: 'Add gate staff',
              actionIcon: Icons.person_add_alt_1_rounded,
              onAction: _openAssignSheet,
            ),
          )
        else
          // Legacy server: flat list with the gate name from each assignment.
          SliverToBoxAdapter(
            child: GroupedSection(
              header: 'Scanning for ${event.title}',
              separatorInset: 68,
              children: [for (final a in _assignments) _staffRow(a, showGate: true)],
            ),
          ),
      ],
    );
  }
}
