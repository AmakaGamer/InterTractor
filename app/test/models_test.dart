import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/models/models.dart';

Map<String, dynamic> _fixture(String name) =>
    jsonDecode(File('test/fixtures/$name').readAsStringSync())
        as Map<String, dynamic>;

// Hand-written sample matching docs/schema/TyreCodeResult.schema.json (synthetic values).
const _sidewallOk = {
  'status': 'ok',
  'confidence': 0.91,
  'needs_verification': false,
  'flags': [
    {'code': 'ocr_correction', 'message': 'O leido como 0', 'field': 'dot'},
  ],
  'origin': 'auto',
  'level': 2,
  'element_id': 'abc_FL',
  'spec': {
    'raw': '205/55R16 91V',
    'normalized': '205/55 R16 91V',
    'width_mm': 205,
    'aspect_ratio': 55,
    'rim_in': 16,
    'load_index': 91,
    'speed_symbol': 'V',
    'dot': {'raw': 'DOT 2419', 'year': 2019, 'week': 24, 'age_years': 7.5},
  },
};

void main() {
  group('Inspection (generated from the backend mocks)', () {
    final inspection = Inspection.fromJson(_fixture('inspection_mock.json'));

    test('parses vehicle and the four seeded tyres in order', () {
      expect(inspection.inspectionId, isNotEmpty);
      expect(inspection.vehicle.plate, '0000XXX');
      expect(inspection.tyres.map((t) => t.position), [
        TyrePosition.fl,
        TyrePosition.fr,
        TyrePosition.rl,
        TyrePosition.rr,
      ]);
      expect(inspection.walkaround, isNull);
    });

    test('mock tread keeps zones, category, origin and the mock flag', () {
      final tread = inspection.tyre(TyrePosition.fl)!.tread!;
      expect(tread.status, ResultStatus.ok);
      expect(tread.origin, Origin.mock);
      expect(tread.category, TreadCategory.ok);
      expect(tread.zones.map((z) => z.zone), [
        TreadZone.inner,
        TreadZone.centre,
        TreadZone.outer,
      ]);
      expect(tread.zoneOf(TreadZone.inner)!.depthMm, 4.6);
      expect(tread.zoneOf(TreadZone.inner)!.uncertaintyMm, 0.4);
      expect(tread.flags.map((f) => f.code), contains('mock_data'));
    });

    test('manual tread is marked manual; untouched slots are null', () {
      final fr = inspection.tyre(TyrePosition.fr)!;
      expect(fr.tread!.origin, Origin.manual);
      expect(fr.tread!.category, TreadCategory.change);
      expect(fr.sidewall, isNull);
      expect(inspection.tyre(TyrePosition.rl)!.tread, isNull);
    });

    test(
      'unmeasurable sidewall has no spec, a reason and needs manual entry',
      () {
        final sidewall = inspection.tyre(TyrePosition.fl)!.sidewall!;
        expect(sidewall.status, ResultStatus.unmeasurable);
        expect(sidewall.status.needsManualEntry, isTrue);
        expect(sidewall.spec, isNull);
        expect(sidewall.reason, isNotEmpty);
        expect(sidewall.needsVerification, isTrue);
      },
    );
  });

  group('TyreCodeResult', () {
    test('parses spec and DOT age', () {
      final r = TyreCodeResult.fromJson(_sidewallOk);
      expect(r.status, ResultStatus.ok);
      expect(r.confidence, 0.91);
      expect(r.spec!.normalized, '205/55 R16 91V');
      expect(r.spec!.rimIn, 16);
      expect(r.spec!.speedSymbol, 'V');
      expect(r.spec!.dot!.year, 2019);
      expect(r.spec!.dot!.ageYears, 7.5);
      expect(r.flags.single.field, 'dot');
    });

    test('missing confidence stays null instead of an invented number', () {
      final r = TyreCodeResult.fromJson({'status': 'low_confidence'});
      expect(r.confidence, isNull);
      expect(r.status, ResultStatus.lowConfidence);
      expect(r.flags, isEmpty);
    });
  });

  group('Job', () {
    test('queued job without result', () {
      final job = Job.fromJson({
        'job_id': 'j1',
        'kind': 'tread',
        'state': 'queued',
        'progress': 0,
        'inspection_id': 'abc',
      });
      expect(job.state, JobState.queued);
      expect(job.state.isFinished, isFalse);
      expect(job.result, isNull);
      expect(job.parsedResult(), isNull);
      expect(job.isSuperseded, isFalse);
    });

    test('done job with error.code=superseded', () {
      final job = Job.fromJson({
        'job_id': 'j2',
        'kind': 'sidewall',
        'state': 'done',
        'progress': 1.0,
        'inspection_id': 'abc',
        'error': {
          'code': 'superseded',
          'message': 'A newer upload replaced this result',
          'element_id': 'abc_FL',
        },
        'result': _sidewallOk,
      });
      expect(job.state.isFinished, isTrue);
      expect(job.isSuperseded, isTrue);
      expect(job.error!.elementId, 'abc_FL');
    });

    test('result is parsed by kind', () {
      final job = Job.fromJson({
        'job_id': 'j3',
        'kind': 'sidewall',
        'state': 'done',
        'result': _sidewallOk,
      });
      expect(job.parsedResult(), isA<TyreCodeResult>());
      final tread = Job.fromJson({
        'job_id': 'j4',
        'kind': 'tread',
        'state': 'done',
        'result': {'status': 'unmeasurable', 'zones': <dynamic>[]},
      });
      expect(tread.parsedResult(), isA<TreadResult>());
    });

    test('failed job keeps its error', () {
      final job = Job.fromJson({
        'job_id': 'j5',
        'kind': 'walkaround',
        'state': 'failed',
        'error': {'code': 'job_failed', 'message': 'boom'},
      });
      expect(job.state, JobState.failed);
      expect(job.error!.code, 'job_failed');
    });
  });

  group('WalkaroundResult', () {
    test('damages, zone, review and evidence', () {
      final r = WalkaroundResult.fromJson({
        'status': 'low_confidence',
        'confidence': 0.6,
        'needs_verification': true,
        'origin': 'mock',
        'damages': [
          {
            'damage_id': 'd1',
            'number': 1,
            'zone': {
              'part': 'front_bumper',
              'side': 'left',
              'detail_es': 'esquina',
            },
            'damage_type': 'scratch',
            'description_es': 'Rayada en paragolpes delantero',
            'confidence': 0.8,
            'status': 'pending_verification',
            'review': 'unreviewed',
            'evidence': [
              {
                'timestamp_s': 4.5,
                'frame_ref': 'f/1.jpg',
                'crop_ref': 'c/1.jpg',
              },
            ],
          },
        ],
        'clean_zones': [
          {'part': 'roof'},
        ],
      });
      final d = r.damages.single;
      expect(d.status, DamageStatus.pendingVerification);
      expect(d.review, ReviewDecision.unreviewed);
      expect(d.zone.detailEs, 'esquina');
      expect(d.evidence.single.cropRef, 'c/1.jpg');
      expect(r.cleanZones.single.part, 'roof');
      expect(
        d.copyWith(review: ReviewDecision.accepted).review,
        ReviewDecision.accepted,
      );
    });
  });

  group('tolerance to new or broken data', () {
    test('unknown enum values map to unknown, not an exception', () {
      final tread = TreadResult.fromJson({
        'status': 'brand_new_status',
        'category': 'excellent',
        'origin': 'satellite',
        'zones': [
          {
            'zone': 'sidewall_left',
            'status': 'ok',
            'depth_mm': 5.0,
            'category': 'excellent',
          },
        ],
      });
      expect(tread.status, ResultStatus.unknown);
      expect(tread.status.needsManualEntry, isTrue);
      expect(tread.category, TreadCategory.unknown);
      expect(tread.origin, Origin.unknown);
      expect(tread.zones.single.zone, TreadZone.unknown);
      final job = Job.fromJson({
        'job_id': 'x',
        'kind': 'hologram',
        'state': 'teleporting',
      });
      expect(job.kind, JobKind.unknown);
      expect(job.state, JobState.unknown);
      expect(TyrePosition.parse('SIDECAR'), TyrePosition.unknown);
    });

    test('unknown keys are ignored and wrong types become null', () {
      final spec = TyreSpec.fromJson({
        'raw': 'x',
        'width_mm': '205',
        'rim_in': 16.0,
        'future_field': 1,
      });
      expect(spec.widthMm, isNull);
      expect(spec.rimIn, 16);
      final inspection = Inspection.fromJson({
        'inspection_id': 'i',
        'tyres': [
          'not an object',
          3,
          {'position': 'FL'},
        ],
        'vehicle': 'oops',
      });
      expect(inspection.tyres.single.position, TyrePosition.fl);
      expect(inspection.vehicle.isEmpty, isTrue);
    });

    test('empty object yields safe defaults', () {
      final inspection = Inspection.fromJson(const {});
      expect(inspection.inspectionId, '');
      expect(inspection.tyres, isEmpty);
      expect(Job.fromJson(const {}).state, JobState.unknown);
    });
  });

  test('Vehicle.toJson omits empty fields', () {
    expect(const Vehicle(plate: '1234ABC', makeModel: '').toJson(), {
      'plate': '1234ABC',
    });
    expect(const Vehicle().toJson(), isEmpty);
  });
}
