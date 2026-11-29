import 'dart:convert';
import 'dart:io';

import 'package:rodi_vision/src/models/models.dart';

/// Report JSON produced by the real backend (`build_report_view` on a realistic inspection).
Map<String, dynamic> reportJson(ReportLang lang) =>
    jsonDecode(
          File('test/fixtures/report_${lang.wire}.json').readAsStringSync(),
        )
        as Map<String, dynamic>;

ReportView reportFixture(ReportLang lang) =>
    ReportView.fromJson(reportJson(lang));
