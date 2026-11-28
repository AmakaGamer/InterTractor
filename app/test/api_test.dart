import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/api/rodi_api.dart';
import 'package:rodi_vision/src/l10n/strings.dart';
import 'package:rodi_vision/src/models/models.dart';

import 'fakes/fake_rodi_api.dart';

const _headers = {'content-type': 'application/json'};

http.Response _json(Object body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: _headers);

HttpRodiApi _api(MockClient mock) =>
    HttpRodiApi('http://10.0.0.2:8000/', httpClient: mock);

UploadImage _img(String name) => UploadImage(
  filename: name,
  bytes: Uint8List.fromList([0xFF, 0xD8, 1, 2, 3]),
);

void main() {
  const jobJson = {
    'job_id': 'j1',
    'kind': 'tread',
    'state': 'queued',
    'progress': 0.0,
    'inspection_id': 'abc',
  };

  group('HttpRodiApi requests', () {
    test(
      'createInspection POSTs the vehicle and parses the 201 Inspection',
      () async {
        late http.Request seen;
        final api = _api(
          MockClient((r) async {
            seen = r;
            return _json({'inspection_id': 'abc', 'tyres': <dynamic>[]}, 201);
          }),
        );
        final inspection = await api.createInspection(
          vehicle: const Vehicle(plate: '1234ABC'),
        );
        expect(seen.method, 'POST');
        expect(seen.url.toString(), 'http://10.0.0.2:8000/inspections');
        expect(jsonDecode(seen.body), {
          'vehicle': {'plate': '1234ABC'},
          'kind': 'check_in',
        });
        expect(inspection.inspectionId, 'abc');
      },
    );

    test('createInspection without vehicle data sends no vehicle', () async {
      late http.Request seen;
      final api = _api(
        MockClient((r) async {
          seen = r;
          return _json({'inspection_id': 'abc'}, 201);
        }),
      );
      await api.createInspection(vehicle: const Vehicle());
      expect((jsonDecode(seen.body) as Map).containsKey('vehicle'), isFalse);
    });

    test(
      'uploadTyre sends multipart field "files" per image and returns the 202 Job',
      () async {
        late http.Request seen;
        final api = _api(
          MockClient((r) async {
            seen = r;
            return _json(jobJson, 202);
          }),
        );
        final job = await api.uploadTyre(
          'abc',
          TyrePosition.fl,
          TyreShotKind.tread,
          [_img('a.jpg'), _img('b.jpg')],
        );
        expect(seen.url.path, '/inspections/abc/tyres/FL/tread');
        expect(seen.headers['content-type'], startsWith('multipart/form-data'));
        expect(
          'name="files"'.allMatches(latin1.decode(seen.bodyBytes)).length,
          2,
        );
        expect(job.jobId, 'j1');
        expect(job.state, JobState.queued);
      },
    );

    test('uploadWalkaround streams the file under field "file"', () async {
      final dir = Directory.systemTemp.createTempSync('rodi_api_test');
      addTearDown(() => dir.deleteSync(recursive: true));
      final video = File('${dir.path}/walk.mp4')
        ..writeAsBytesSync([0, 0, 0, 24, 102, 116, 121, 112]);
      late http.Request seen;
      final api = _api(
        MockClient((r) async {
          seen = r;
          return _json({...jobJson, 'kind': 'walkaround'}, 202);
        }),
      );
      final job = await api.uploadWalkaround('abc', video.path);
      expect(seen.url.path, '/inspections/abc/walkaround');
      expect(latin1.decode(seen.bodyBytes), contains('name="file"'));
      expect(job.kind, JobKind.walkaround);
    });

    test(
      'uploadWalkaround with a missing local file is a non-retryable error',
      () async {
        final api = _api(MockClient((r) async => _json(jobJson, 202)));
        await expectLater(
          api.uploadWalkaround('abc', '/definitely/not/here.mp4'),
          throwsA(
            isA<ApiException>().having((e) => e.retryable, 'retryable', false),
          ),
        );
      },
    );

    test(
      'putSidewallText, putTread and patchDamage send the documented bodies',
      () async {
        final seen = <http.Request>[];
        final api = _api(
          MockClient((r) async {
            seen.add(r);
            if (r.method == 'PATCH') {
              return _json({
                'damage_id': 'd1',
                'number': 1,
                'zone': {'part': 'roof'},
                'description_es': 'x',
                'status': 'confirmed',
                'review': 'accepted',
              });
            }
            return _json({'inspection_id': 'abc'});
          }),
        );
        await api.putSidewallText('abc', TyrePosition.rr, '205/55 R16 91V');
        await api.putTread(
          'abc',
          TyrePosition.rr,
          innerMm: 2.5,
          centreMm: 3.0,
          outerMm: 2.8,
        );
        final damage = await api.patchDamage(
          'abc',
          'd1',
          ReviewDecision.accepted,
          note: 'ok',
        );

        expect(seen[0].method, 'PUT');
        expect(seen[0].url.path, '/inspections/abc/tyres/RR/sidewall');
        expect(jsonDecode(seen[0].body), {'text': '205/55 R16 91V'});
        expect(seen[1].url.path, '/inspections/abc/tyres/RR/tread');
        expect(jsonDecode(seen[1].body), {
          'inner_mm': 2.5,
          'centre_mm': 3.0,
          'outer_mm': 2.8,
        });
        expect(seen[2].method, 'PATCH');
        expect(seen[2].url.path, '/inspections/abc/damages/d1');
        expect(jsonDecode(seen[2].body), {
          'review': 'accepted',
          'review_note': 'ok',
        });
        expect(damage.review, ReviewDecision.accepted);
      },
    );

    test('ids are percent-encoded so they cannot alter the route', () async {
      late http.Request seen;
      final api = _api(
        MockClient((r) async {
          seen = r;
          return _json({'inspection_id': 'x'});
        }),
      );
      await api.getInspection('a/../b');
      expect(seen.url.path, '/inspections/a%2F..%2Fb');
    });
  });

  group('HttpRodiApi responses', () {
    test('getJob parses a done job with error.code=superseded', () async {
      final api = _api(
        MockClient(
          (r) async => _json({
            'job_id': 'j1',
            'kind': 'sidewall',
            'state': 'done',
            'error': {'code': 'superseded', 'message': 'replaced'},
          }),
        ),
      );
      final job = await api.getJob('j1');
      expect(job.state, JobState.done);
      expect(job.isSuperseded, isTrue);
    });

    test(
      '415 maps to a Spanish, non-retryable error with the server code',
      () async {
        final api = _api(
          MockClient(
            (r) async =>
                _json({'code': 'unsupported_media', 'message': 'HEIC'}, 415),
          ),
        );
        await expectLater(
          api.uploadTyre('abc', TyrePosition.fl, TyreShotKind.sidewall, [
            _img('a.heic'),
          ]),
          throwsA(
            isA<ApiException>()
                .having((e) => e.code, 'code', 'unsupported_media')
                .having((e) => e.statusCode, 'status', 415)
                .having((e) => e.retryable, 'retryable', false)
                .having(
                  (e) => e.message,
                  'message',
                  Strings.errUnsupportedMedia,
                ),
          ),
        );
      },
    );

    test('413 and 422 are not retryable', () async {
      for (final status in [413, 422]) {
        final api = _api(
          MockClient((r) async => _json({'code': 'x', 'message': 'm'}, status)),
        );
        await expectLater(
          api.getInspection('abc'),
          throwsA(
            isA<ApiException>().having((e) => e.retryable, 'retryable', false),
          ),
        );
      }
    });

    test('5xx is retryable even with a non-JSON body', () async {
      final api = _api(
        MockClient((r) async => http.Response('<html>oops</html>', 503)),
      );
      await expectLater(
        api.getJob('j1'),
        throwsA(
          isA<ApiException>()
              .having((e) => e.retryable, 'retryable', true)
              .having((e) => e.code, 'code', 'http_503')
              .having((e) => e.message, 'message', Strings.errServer),
        ),
      );
    });

    test('network failure is retryable', () async {
      final api = _api(
        MockClient((r) async => throw const SocketException('down')),
      );
      await expectLater(
        api.getInspection('abc'),
        throwsA(
          isA<ApiException>()
              .having((e) => e.code, 'code', 'network')
              .having((e) => e.retryable, 'retryable', true),
        ),
      );
    });

    test('malformed JSON on a 200 is bad_response, not a crash', () async {
      final api = _api(
        MockClient((r) async => http.Response('{not json', 200)),
      );
      await expectLater(
        api.getInspection('abc'),
        throwsA(
          isA<ApiException>().having((e) => e.code, 'code', 'bad_response'),
        ),
      );
    });

    test('a JSON array instead of an object is bad_response', () async {
      final api = _api(MockClient((r) async => _json([1, 2, 3])));
      await expectLater(
        api.getJob('j'),
        throwsA(
          isA<ApiException>().having((e) => e.code, 'code', 'bad_response'),
        ),
      );
    });
  });

  group('FakeRodiApi', () {
    test('walks a job queued -> running -> done and records uploads', () async {
      final fake = FakeRodiApi();
      final job = await fake.uploadTyre(
        'insp-1',
        TyrePosition.fl,
        TyreShotKind.tread,
        [_img('a.jpg')],
      );
      expect(job.state, JobState.queued);
      expect((await fake.getJob(job.jobId)).state, JobState.running);
      final done = await fake.getJob(job.jobId);
      expect(done.state, JobState.done);
      expect(done.kind, JobKind.tread);
      expect(fake.uploads.single.imageCount, 1);
    });

    test(
      'failNext throws the scripted errors in order, then recovers',
      () async {
        final fake = FakeRodiApi()
          ..failNext(const [
            ApiException('down', retryable: true),
            ApiException('bad', code: 'x', statusCode: 415),
          ]);
        await expectLater(
          fake.getInspection('insp-1'),
          throwsA(isA<ApiException>()),
        );
        await expectLater(
          fake.getInspection('insp-1'),
          throwsA(isA<ApiException>()),
        );
        expect((await fake.getInspection('insp-1')).inspectionId, 'insp-1');
      },
    );
  });
}
