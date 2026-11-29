import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:dio/dio.dart';
import '../../core/api_client.dart';
import '../../providers/event_provider.dart';
import '../../ui/ui.dart';
import '../common/format.dart';
import '../common/passes.dart';

/// Guests (everyone registered, with Check in / Check out), Arrivals (who came in, newest first) and
/// Gate activity (every scan at the gates, with an All / Problems filter).
enum _View { guests, arrivals, activity }

class AttendeesScreen extends ConsumerStatefulWidget {
  const AttendeesScreen({super.key});

  @override
  ConsumerState<AttendeesScreen> createState() => _AttendeesScreenState();
}

class _AttendeesScreenState extends ConsumerState<AttendeesScreen> {
  final _api = ApiClient();
  final _searchCtrl = TextEditingController();
  Timer? _debounce;
  int _requestId = 0;

  List<Map<String, dynamic>> _attendees = [];
  bool _loading = false;
  bool _loadedOnce = false;
  String? _error;
  String _statusFilter = 'all';
  final Set<String> _busyTokens = {};
  _View _view = _View.guests;

  // Gate activity: GET /api/events/<id>/gate/logs/ (paged with offset)
  static const _logPage = 50;
  List<Map<String, dynamic>> _logs = [];
  int _logCount = 0;
  Map<String, int> _logTotals = {};
  bool _problemsOnly = false;
  bool _logsLoading = false;
  bool _logsLoadedOnce = false;
  bool _loadingMoreLogs = false;
  String? _logsError;
  int _logsRequestId = 0;

  @override
  void initState() {
    super.initState();
    _load();
    // Reload when the organizer switches events.
    ref.listenManual(eventProvider.select((s) => s.currentEvent?.id), (prev, next) {
      if (prev != next) {
        _searchCtrl.clear();
        _load();
        setState(() {
          _logs = [];
          _logsLoadedOnce = false;
        });
        if (_view == _View.activity) _loadLogs();
      }
    });
  }

  Future<void> _load([String? search]) async {
    final eventId = ref.read(eventProvider).currentEvent?.id;
    if (eventId == null) return;
    final id = ++_requestId;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final resp = await _api.get(
        '/api/events/$eventId/tickets/',
        queryParameters: search != null && search.isNotEmpty ? {'search': search} : null,
      );
      final data = resp.data;
      final list = (data is List)
          ? data
          : (data is Map && data['results'] is List)
              ? data['results'] as List
              : [];
      if (!mounted || id != _requestId) return; // a newer search is in flight
      setState(() {
        _attendees = List<Map<String, dynamic>>.from(list);
        _loadedOnce = true;
      });
    } on DioException catch (e) {
      if (!mounted || id != _requestId) return;
      setState(() => _error = _api.errorMessage(e));
    } catch (e) {
      if (!mounted || id != _requestId) return;
      setState(() => _error = 'Something went wrong: $e');
    } finally {
      if (mounted && id == _requestId) setState(() => _loading = false);
    }
  }

  void _onSearchChanged(String v) {
    setState(() {});
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 350), () {
      if (_view == _View.activity) {
        _loadLogs();
      } else {
        _load(v.trim());
      }
    });
  }

  Future<void> _loadLogs({bool more = false}) async {
    final eventId = ref.read(eventProvider).currentEvent?.id;
    if (eventId == null) return;
    final id = ++_logsRequestId;
    final search = _searchCtrl.text.trim();
    setState(() {
      if (more) {
        _loadingMoreLogs = true;
      } else {
        _logsLoading = true;
        _logsError = null;
      }
    });
    try {
      final resp = await _api.get('/api/events/$eventId/gate/logs/', queryParameters: {
        'limit': _logPage,
        'offset': more ? _logs.length : 0,
        if (_problemsOnly) 'result': 'problem',
        if (search.isNotEmpty) 'search': search,
      });
      final data = resp.data is Map ? resp.data as Map : const {};
      final rows = [
        for (final r in (data['results'] is List ? data['results'] as List : const []))
          if (r is Map) Map<String, dynamic>.from(r),
      ];
      final totals = <String, int>{
        if (data['totals'] is Map)
          for (final e in (data['totals'] as Map).entries) '${e.key}': (e.value as num?)?.toInt() ?? 0,
      };
      if (!mounted || id != _logsRequestId) return;
      setState(() {
        _logs = more ? [..._logs, ...rows] : rows;
        _logCount = (data['count'] as num?)?.toInt() ?? _logs.length;
        _logTotals = totals;
        _logsLoadedOnce = true;
      });
    } on DioException catch (e) {
      if (!mounted || id != _logsRequestId) return;
      if (more) {
        AppToast.error(context, _api.errorMessage(e));
      } else {
        setState(() => _logsError = _api.errorMessage(e));
      }
    } finally {
      if (mounted && id == _logsRequestId) {
        setState(() {
          _logsLoading = false;
          _loadingMoreLogs = false;
        });
      }
    }
  }

  void _setView(_View v) {
    if (v == _view) return;
    setState(() => _view = v);
    final search = _searchCtrl.text.trim();
    if (v == _View.activity) {
      _loadLogs();
    } else {
      _load(search); // refresh who is inside
    }
  }

  void _setProblemsOnly(bool v) {
    if (v == _problemsOnly) return;
    setState(() => _problemsOnly = v);
    _loadLogs();
  }

  Future<void> _refresh() async {
    final search = _searchCtrl.text.trim();
    if (_view == _View.activity) return _loadLogs();
    return _load(search);
  }

  Future<void> _quickGateScan(String qrToken, String scanType, String attendeeName) async {
    final eventId = ref.read(eventProvider).currentEvent?.id;
    if (eventId == null) return;

    setState(() => _busyTokens.add(qrToken));
    try {
      final resp = await _api.post('/api/events/$eventId/gate/scan/', data: {
        'qr_token': qrToken,
        'scan_type': scanType,
        'gate_name': 'Guest list', // same as the web guest list, so Gate activity shows where it came from
      });
      final msg = resp.data is Map ? resp.data['message']?.toString() : null;
      if (mounted) {
        AppToast.success(
          context,
          msg ?? (scanType == 'gate_in' ? '$attendeeName checked in' : '$attendeeName checked out'),
        );
      }
      _load(_searchCtrl.text.trim());
      if (_logsLoadedOnce) _loadLogs();
      ref.read(eventProvider.notifier).fetchStats(eventId);
    } on DioException catch (e) {
      if (mounted) AppToast.error(context, _api.errorMessage(e));
    } finally {
      if (mounted) setState(() => _busyTokens.remove(qrToken));
    }
  }

  void _openPass(Map<String, dynamic> a) {
    final status = a['status']?.toString();
    final qrToken = a['qr_token']?.toString() ?? a['ticket_number']?.toString() ?? '';
    final name = a['attendee_name']?.toString() ?? 'Attendee';
    final isInside = status == 'checked_in';
    final event = ref.read(eventProvider).currentEvent;

    showTicketPassSheet(
      context,
      pass: passFromAttendee(a, event: event),
      actions: [
        if (qrToken.isNotEmpty && status != 'cancelled')
          Builder(
            builder: (ctx) => PrimaryButton(
              label: isInside ? 'Check out' : 'Check in',
              icon: isInside ? Icons.logout_rounded : Icons.login_rounded,
              tone: isInside ? ButtonTone.warning : ButtonTone.success,
              onPressed: () {
                Navigator.pop(ctx);
                _quickGateScan(qrToken, isInside ? 'gate_out' : 'gate_in', name);
              },
            ),
          ),
      ],
    );
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _searchCtrl.dispose();
    super.dispose();
  }

  int _count(String status) => _attendees.where((a) => a['status'] == status).length;

  /// People who came in, newest arrival first.
  List<Map<String, dynamic>> get _arrivals {
    final list = _attendees.where((a) => Fmt.parse(a['first_check_in']?.toString()) != null).toList();
    list.sort((a, b) => Fmt.parse(b['first_check_in']?.toString())!.compareTo(Fmt.parse(a['first_check_in']?.toString())!));
    return list;
  }

  int _total(List<String> results) => results.fold(0, (sum, r) => sum + (_logTotals[r] ?? 0));

  @override
  Widget build(BuildContext context) {
    final event = ref.watch(eventProvider).currentEvent;
    final filtered = _attendees.where((a) {
      if (_statusFilter == 'all') return true;
      return a['status'] == _statusFilter;
    }).toList();
    final searching = _searchCtrl.text.trim().isNotEmpty;

    return AppScaffold(
      title: 'Attendees',
      onRefresh: event == null ? null : _refresh,
      slivers: [
        if (event == null)
          const SliverFillRemaining(
            hasScrollBody: false,
            child: EmptyState(
              icon: Icons.event_outlined,
              title: 'No event selected',
              message: 'Pick an event on the Home tab to see who registered.',
            ),
          )
        else ...[
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: SegmentedControl<_View>(
                segments: const [
                  Segment(_View.guests, 'Guests'),
                  Segment(_View.arrivals, 'Arrivals'),
                  Segment(_View.activity, 'Gate activity'),
                ],
                selected: _view,
                onChanged: _setView,
              ),
            ),
          ),
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: _SearchField(
                controller: _searchCtrl,
                hint: _view == _View.activity ? 'Search name or ticket code' : 'Search name, email or ticket code',
                onChanged: _onSearchChanged,
                onClear: () {
                  _searchCtrl.clear();
                  _onSearchChanged('');
                },
              ),
            ),
          ),
          if (_view == _View.arrivals)
            ..._arrivalSlivers(searching)
          else if (_view == _View.activity)
            ..._activitySlivers(searching)
          else ...[
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 16),
              child: FilterPills<String>(
                selected: _statusFilter,
                onChanged: (v) => setState(() => _statusFilter = v),
                segments: [
                  Segment('all', 'All', count: _attendees.length),
                  Segment('checked_in', 'Checked in', count: _count('checked_in')),
                  Segment('checked_out', 'Checked out', count: _count('checked_out')),
                  Segment('valid', 'Registered', count: _count('valid')),
                ],
              ),
            ),
          ),
          if (_error != null && _attendees.isEmpty)
            SliverFillRemaining(
              hasScrollBody: false,
              child: ErrorState(
                title: "Couldn't load attendees",
                message: _error!,
                onRetry: () => _load(_searchCtrl.text.trim()),
              ),
            )
          else if (_loading && !_loadedOnce)
            const SliverToBoxAdapter(child: LoadingList())
          else if (filtered.isEmpty)
            SliverFillRemaining(
              hasScrollBody: false,
              child: searching || _statusFilter != 'all'
                  ? EmptyState(
                      icon: Icons.person_search_outlined,
                      title: 'No matches',
                      message: searching
                          ? 'No one matches "${_searchCtrl.text.trim()}". Try a name, email or ticket code.'
                          : 'No attendees with this status yet.',
                      actionLabel: 'Show everyone',
                      onAction: () {
                        _searchCtrl.clear();
                        setState(() => _statusFilter = 'all');
                        _load();
                      },
                    )
                  : const EmptyState(
                      icon: Icons.people_outline_rounded,
                      title: 'No registrations yet',
                      message: 'Share the event link so people can register. Their passes appear here.',
                    ),
            )
          else
            _AttendeeList(
              attendees: filtered,
              busyTokens: _busyTokens,
              onTap: _openPass,
            ),
          ],
        ],
      ],
    );
  }

  List<Widget> _arrivalSlivers(bool searching) {
    final arrivals = _arrivals;
    final inside = arrivals.where((a) => a['status'] == 'checked_in').length;
    if (_error != null && _attendees.isEmpty) {
      return [
        SliverFillRemaining(
          hasScrollBody: false,
          child: ErrorState(title: "Couldn't load arrivals", message: _error!, onRetry: _refresh),
        ),
      ];
    }
    if (_loading && !_loadedOnce) return const [SliverToBoxAdapter(child: LoadingList())];
    if (arrivals.isEmpty) {
      return [
        SliverFillRemaining(
          hasScrollBody: false,
          child: EmptyState(
            icon: Icons.login_rounded,
            title: searching ? 'No matches' : 'No arrivals yet',
            message: searching
                ? 'No one who arrived matches "${_searchCtrl.text.trim()}".'
                : 'People appear here as soon as they are checked in at the gate.',
          ),
        ),
      ];
    }
    return [
      SliverToBoxAdapter(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
          child: Text(
            '${Fmt.plural(arrivals.length, 'arrival')} · ${Fmt.number(inside)} inside now',
            style: AppType.groupHeader,
          ),
        ),
      ),
      _AttendeeList(attendees: arrivals, busyTokens: _busyTokens, onTap: _openPass, arrivals: true),
    ];
  }

  List<Widget> _activitySlivers(bool searching) {
    final problems = _total(['duplicate', 'not_in', 'invalid']);
    final all = _total(['success', 'duplicate', 'not_in', 'invalid']);
    final pills = SliverToBoxAdapter(
      child: Padding(
        padding: const EdgeInsets.only(bottom: 16),
        child: FilterPills<bool>(
          selected: _problemsOnly,
          onChanged: _setProblemsOnly,
          segments: [
            Segment(false, 'All', count: all),
            Segment(true, 'Problems', count: problems),
          ],
        ),
      ),
    );
    if (_logsError != null && _logs.isEmpty) {
      return [
        pills,
        SliverFillRemaining(
          hasScrollBody: false,
          child: ErrorState(title: "Couldn't load gate activity", message: _logsError!, onRetry: _loadLogs),
        ),
      ];
    }
    if (_logsLoading && !_logsLoadedOnce) return [pills, const SliverToBoxAdapter(child: LoadingList())];
    if (_logs.isEmpty) {
      return [
        pills,
        SliverFillRemaining(
          hasScrollBody: false,
          child: EmptyState(
            icon: _problemsOnly ? Icons.verified_outlined : Icons.qr_code_scanner_rounded,
            title: searching ? 'No matches' : (_problemsOnly ? 'No problems' : 'No scans yet'),
            message: searching
                ? 'No scans match "${_searchCtrl.text.trim()}".'
                : (_problemsOnly
                    ? 'Every scan at the gates went through.'
                    : 'Every scan at the gates shows up here: who, where, when and by whom.'),
          ),
        ),
      ];
    }
    return [
      pills,
      SliverToBoxAdapter(
        child: GroupedSection(
          header: '${Fmt.plural(_logCount, 'scan')}${_problemsOnly ? ' with a problem' : ''}',
          separatorInset: 58,
          children: [for (final l in _logs) _logRow(l)],
        ),
      ),
      if (_logs.length < _logCount)
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.only(top: 4, bottom: 8),
            child: PrimaryButton(
              label: 'Show more',
              tone: ButtonTone.neutral,
              tonal: true,
              loading: _loadingMoreLogs,
              onPressed: () => _loadLogs(more: true),
            ),
          ),
        ),
    ];
  }

  Widget _logRow(Map<String, dynamic> l) {
    final result = l['result']?.toString() ?? '';
    final out = l['scan_type']?.toString() == 'gate_out';
    final (IconData icon, Color color, String what) = switch (result) {
      'success' => out
          ? (Icons.logout_rounded, AppColors.ink500, 'Checked out')
          : (Icons.login_rounded, AppColors.success, 'Checked in'),
      'duplicate' => (Icons.repeat_rounded, AppColors.marigoldDark, 'Already inside'),
      'not_in' => (Icons.do_not_disturb_on_outlined, AppColors.marigoldDark, "Can't check out: not inside"),
      'invalid' => (Icons.error_outline_rounded, AppColors.danger, 'Invalid pass'),
      _ => (Icons.qr_code_rounded, AppColors.ink500, result),
    };
    final name = (l['attendee_name']?.toString().trim().isNotEmpty ?? false)
        ? l['attendee_name'].toString().trim()
        : (l['ticket_number']?.toString() ?? 'Pass');
    final gate = l['gate_name']?.toString().trim() ?? '';
    final by = l['scanned_by_name']?.toString().trim() ?? '';
    return ListRow(
      leading: RowIcon(icon, background: color),
      title: name,
      subtitleWidget: Text(
        [what, if (gate.isNotEmpty) gate, if (by.isNotEmpty) 'by $by'].join(' · '),
        style: AppType.rowSubtitle.copyWith(color: result == 'success' ? null : color),
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
      ),
      trailing: Text(Fmt.timeIso(l['scanned_at']?.toString()), style: AppType.caption),
    );
  }
}

class _SearchField extends StatelessWidget {
  final TextEditingController controller;
  final ValueChanged<String> onChanged;
  final VoidCallback onClear;
  final String hint;
  const _SearchField({
    required this.controller,
    required this.onChanged,
    required this.onClear,
    this.hint = 'Search name, email or ticket code',
  });

  @override
  Widget build(BuildContext context) {
    return TextField(
      controller: controller,
      onChanged: onChanged,
      textInputAction: TextInputAction.search,
      style: AppType.body(16),
      decoration: InputDecoration(
        hintText: hint,
        prefixIcon: const Icon(Icons.search_rounded),
        filled: true,
        fillColor: AppColors.ink100,
        contentPadding: const EdgeInsets.symmetric(vertical: 12),
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(AppRadius.md), borderSide: BorderSide.none),
        enabledBorder:
            OutlineInputBorder(borderRadius: BorderRadius.circular(AppRadius.md), borderSide: BorderSide.none),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(AppRadius.md),
          borderSide: const BorderSide(color: AppColors.brand, width: 1.5),
        ),
        suffixIcon: controller.text.isEmpty
            ? null
            : IconButton(tooltip: 'Clear search', icon: const Icon(Icons.cancel_rounded, size: 20), onPressed: onClear),
      ),
    );
  }
}

/// Phones: one inset-grouped list. Tablets: two grouped columns.
class _AttendeeList extends StatelessWidget {
  final List<Map<String, dynamic>> attendees;
  final Set<String> busyTokens;
  final ValueChanged<Map<String, dynamic>> onTap;

  /// Arrivals view: arrival time in the subtitle, Inside / Left on the right.
  final bool arrivals;
  const _AttendeeList({required this.attendees, required this.busyTokens, required this.onTap, this.arrivals = false});

  Widget _arrivalBadge(String? status) => switch (status) {
        'checked_in' => const StatusBadge('Inside', tone: Tone.success),
        'checked_out' => const StatusBadge('Left', tone: Tone.neutral),
        _ => StatusBadge(TicketStatus.label(status), tone: TicketStatus.tone(status)),
      };

  Widget _row(Map<String, dynamic> a) {
    final status = a['status']?.toString();
    final name = a['attendee_name']?.toString() ?? 'Attendee';
    final code = a['ticket_number']?.toString() ?? '';
    final email = a['attendee_email']?.toString() ?? '';
    final token = a['qr_token']?.toString() ?? code;
    final type = a['ticket_type_name']?.toString().trim() ?? '';
    final arrived = Fmt.timeIso(a['first_check_in']?.toString());
    return ListRow(
      leading: InitialsAvatar(name: name),
      title: name,
      subtitleWidget: Text.rich(
        TextSpan(children: [
          if (arrivals && arrived.isNotEmpty) ...[
            TextSpan(text: 'In at $arrived', style: AppType.body(13, weight: FontWeight.w600, color: AppColors.textPrimary, height: 1.35)),
            if (type.isNotEmpty || code.isNotEmpty) const TextSpan(text: '  ·  '),
          ],
          if (type.isNotEmpty)
            TextSpan(text: type, style: AppType.body(13, weight: FontWeight.w600, color: AppColors.brand, height: 1.35)),
          if (type.isNotEmpty && (code.isNotEmpty || (!arrivals && email.isNotEmpty))) const TextSpan(text: '  ·  '),
          if (code.isNotEmpty) TextSpan(text: code, style: AppType.mono(12, color: AppColors.ink600)),
          if (!arrivals && code.isNotEmpty && email.isNotEmpty) const TextSpan(text: '  ·  '),
          if (!arrivals && email.isNotEmpty) TextSpan(text: email),
        ]),
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
        style: AppType.rowSubtitle,
      ),
      trailing: busyTokens.contains(token)
          ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
          : arrivals
              ? _arrivalBadge(status)
              : StatusBadge(TicketStatus.label(status), tone: TicketStatus.tone(status)),
      onTap: () => onTap(a),
    );
  }

  @override
  Widget build(BuildContext context) {
    return SliverLayoutBuilder(builder: (context, c) {
      final twoCol = c.crossAxisExtent >= 720;
      if (!twoCol) {
        // Lazily built inset-grouped list.
        return DecoratedSliver(
          decoration: BoxDecoration(
            color: AppColors.surface,
            borderRadius: BorderRadius.circular(AppRadius.md + 2),
            border: Border.all(color: AppColors.ink200.withValues(alpha: 0.7), width: 0.5),
          ),
          sliver: SliverList.separated(
            itemCount: attendees.length,
            itemBuilder: (_, i) => Material(type: MaterialType.transparency, child: _row(attendees[i])),
            separatorBuilder: (_, __) => const Padding(
              padding: EdgeInsets.only(left: 68),
              child: Divider(height: 0.5),
            ),
          ),
        );
      }
      final half = (attendees.length / 2).ceil();
      return SliverToBoxAdapter(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: GroupedSection(
                separatorInset: 68,
                children: [for (final a in attendees.take(half)) _row(a)],
              ),
            ),
            const SizedBox(width: 16),
            Expanded(
              child: half < attendees.length
                  ? GroupedSection(
                      separatorInset: 68,
                      children: [for (final a in attendees.skip(half)) _row(a)],
                    )
                  : const SizedBox(),
            ),
          ],
        ),
      );
    });
  }
}
