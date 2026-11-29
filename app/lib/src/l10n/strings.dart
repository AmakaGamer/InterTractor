/// All user-facing text of the capture flow (Spanish). One place so a Catalan class can be added later.
/// Written by a model: have a Spanish speaker proofread it before the demo.
abstract final class Strings {
  // App / generic
  static const appName = 'Rodi Vision';
  static const continueLabel = 'Continuar';
  static const retry = 'Reintentar';
  static const back = 'Atrás';
  static const finish = 'Terminar';
  static const cancel = 'Cancelar';
  static const save = 'Guardar';
  static const edit = 'Editar';

  // Vehicle
  static const vehicleTitle = 'Vehículo';
  static const plateLabel = 'Matrícula (opcional)';
  static const makeModelLabel = 'Marca y modelo (opcional)';
  static const startInspection = 'Empezar inspección';
  static const skipVehicleData = 'Saltar datos';

  // Capture
  static const tyreDi = 'Neumático delantero izquierdo';
  static const tyreDd = 'Neumático delantero derecho';
  static const tyreTd = 'Neumático trasero derecho';
  static const tyreTi = 'Neumático trasero izquierdo';
  static const shotSidewall = 'Lateral';
  static const shotTread = 'Banda de rodadura';
  static const addAnother = 'Añadir otra';
  static const shutter = 'Hacer foto';
  static const redoLast = 'Repetir la última';
  static const walkaroundTitle = 'Da la vuelta al coche';
  static const walkaroundHint = 'Grábalo entero en 30–60 segundos';
  static const recordStart = 'Empezar a grabar';
  static const recordStop = 'Parar';
  static const cameraDenied = 'Sin permiso de cámara';
  static const openSettings = 'Abrir ajustes';
  static const enterManually = 'Introducir los datos a mano';

  // Upload badges
  static const uploadWaiting = 'En cola';
  static const uploadUploading = 'Enviando';
  static const uploadProcessing = 'Procesando';
  static const uploadDone = 'Enviada';
  static const uploadFailed = 'Error al enviar';

  // Review
  static const reviewTitle = 'Revisión';
  static const processing = 'Procesando...';
  static const verify = 'Verificar';
  static const confirm = 'Confirmar';
  static const reject = 'Rechazar';
  static const failedUploadsBanner = 'Algunas fotos no se han enviado';
  static const notMeasured = 'Sin medir';

  // Tread traffic light (slide terms)
  static const treadOk = 'Correcto';
  static const treadPlan = 'Planificar';
  static const treadChange = 'Cambiar';
  static const treadIllegal = 'Ilegal';
  static const treadUnknown = 'Sin datos';

  // Manual entry
  static const tyreCodeLabel = 'Código del neumático (p. ej. 205/55 R16 91V)';
  static const depthInnerLabel = 'Profundidad interior (mm)';
  static const depthCentreLabel = 'Profundidad centro (mm)';
  static const depthOuterLabel = 'Profundidad exterior (mm)';
  static const depthInvalid = 'Introduce un valor entre 0 y 12 mm';

  // Errors (API layer)
  static const errNetwork =
      'No hay conexión con el servidor. Comprueba la red.';
  static const errTimeout = 'El servidor tarda demasiado en responder.';
  static const errServer = 'El servidor ha fallado. Se reintentará.';
  static const errBadResponse = 'Respuesta inesperada del servidor.';
  static const errUnsupportedMedia = 'Formato no admitido: usa JPEG o PNG.';
  static const errTooLarge = 'El archivo es demasiado grande.';
  static const errRejected = 'El servidor ha rechazado la petición.';

  // Connection screen
  static const serverAddressLabel = 'Dirección del servidor';
  static const checkConnection = 'Comprobar conexión';
  static const connected = 'Conectado';
  static const mockDataSuffix = '(datos de prueba)';
  static const brandWordmark = 'RODI';
  static const connectionTagline =
      'Neumáticos y carrocería del coche, medidos y fotografiados en menos de 3 minutos.';
  static const connectionChecking = 'Comprobando…';
  static const connectionErrorHint =
      'Revisa la dirección y que el servidor esté en marcha.';
  static const vehicleSubtitle =
      'Opcional: ayuda a identificar el coche en el informe.';
  static const reviewCarMapLabel = 'Estado de los neumáticos';
  static const reportSectionTyres = 'Neumáticos';

  // Vehicle screen (appended)
  static const inspectionStarted = 'Inspección creada';
  static const errUnexpected = 'Algo ha fallado. Inténtalo de nuevo.';

  // Review widgets (M1-5, appended)
  static const enterManuallyBtn = 'Introducir manualmente';
  static const needsVerification = 'Verificar';
  static const originManual = 'Manual';
  static const originMock = 'Simulado';
  static const depthInner = 'Interior';
  static const depthCentre = 'Centro';
  static const depthOuter = 'Exterior';
  static const treadSection = 'Banda de rodadura';
  static const dotLabel = 'Fabricación';
  static const dotUnknown = 'Fecha ilegible';

  // Existing photos/videos (gallery on the phone, file dialog on the laptop).
  static const fromGallery = 'Galería';
  static const skipPhotos = 'Saltar al vídeo';
  static const skipVideo = 'Saltar vídeo';
  static const pickVideo = 'Elegir vídeo';
  static const noCameraPreview =
      'Sin cámara: pulsa el disparador para elegir una foto guardada';

  // Sidewall code breakdown (same fields as RODI's slide).
  static const sizeNotRead = 'Medida no leída';
  static const rawTextLabel = 'Texto leído';
  static const fieldNotRead = 'No leído';
  static const fieldCheck = 'Comprobar';
  static const fieldWidth = 'Ancho';
  static const fieldProfile = 'Perfil';
  static const fieldConstruction = 'Construcción';
  static const fieldRim = 'Llanta';
  static const fieldLoad = 'Índice de carga';
  static const fieldSpeed = 'Velocidad máxima';
  static const fieldDot = 'Fabricación (DOT)';
  static String widthMeaning(int mm) => '$mm mm';
  static String profileMeaning(int pct) => 'alto del flanco: $pct % del ancho';
  static const constructionRadial = 'radial';
  static const constructionDiagonal = 'diagonal';
  static const constructionBelted = 'diagonal cinturada';
  static String rimMeaning(String inches) => '$inches pulgadas de diámetro';
  static String loadMeaning(int kg) => '$kg kg por neumático';
  static String speedMeaning(int kmh) => '$kmh km/h';
  static String dotMeaning(int week, int year) => 'semana $week de $year';
  static String ageYears(int years) => switch (years) {
    0 => 'menos de 1 año',
    1 => '1 año',
    _ => '$years años',
  };
  static const noResultYet = 'Procesando...';
  static const flagGlare = 'Reflejos en la foto';
  static const flagNearThreshold = 'Cerca de un límite';
  static const flagMockData = 'Datos de prueba';
  static const flagOther = 'Aviso';
  static const damageConfirmed = 'Confirmado';
  static const damageRejected = 'Rechazado';
  static const damagePending = 'Por verificar';
  static const depthInvalid20 = 'Introduce un valor entre 0 y 20 mm';
  static const depthRequired = 'Obligatorio';
  static const tyreCodeRequired = 'Escribe el código del neumático';
  static const manualTyreCodeTitle = 'Código del neumático';
  static const manualDepthsTitle = 'Profundidad del dibujo';

  // Capture / video / resume flow (M1-4, appended)
  static const posFl = 'Delantera izquierda';
  static const posFr = 'Delantera derecha';
  static const posRr = 'Trasera derecha';
  static const posRl = 'Trasera izquierda';
  static const kindSidewall = 'Flanco';
  static const kindTread = 'Banda de rodadura';
  static const redo = 'Repetir';
  static const continueToVideo = 'Continuar al vídeo';
  static const backToPhotos = 'Volver a las fotos';
  static const retakeMessage = 'La foto no es válida. Repítela.';
  static const captureFailed =
      'No se ha podido hacer la foto. Inténtalo de nuevo.';
  static const cameraStarting = 'Abriendo la cámara...';
  static const cameraSwitching = 'Preparando cámara…';
  static const cameraDeniedHelp =
      'Rodi Vision necesita la cámara para fotografiar los neumáticos. Permite el acceso en los ajustes del móvil y reintenta.';
  static const cameraUnavailable =
      'No se puede usar la cámara en este dispositivo.';
  static const chipUploading = 'Subiendo';
  static const chipDone = 'Listo';
  static const videoAutoStopped = 'Grabación detenida a los 90 segundos.';
  static const videoFailed =
      'No se ha podido grabar el vídeo. Inténtalo de nuevo.';
  static const resumeTitle = 'Inspección en curso';
  static const resumeBody =
      'Hay una inspección sin terminar. ¿Quieres continuarla o empezar una nueva?';
  static const resumeContinue = 'Continuar inspección';
  static const resumeNew = 'Nueva';
  static const errCannotConnect = 'No se puede conectar con';
  static const errCheckSameNetwork =
      'Comprueba que el portátil y el móvil están en la misma red.';
  static const errServerAnswered = 'El servidor ha respondido';

  static String photosLeft(int count) =>
      count == 1 ? 'Queda 1 foto' : 'Quedan $count fotos';

  static String shotsOfSlot(int count) =>
      count == 1 ? '1 foto' : '$count fotos';

  static const videoLabel = 'Vídeo';

  // Review screen (M1-6)
  static const noPhoto = 'Sin foto';
  static const finalize = 'Finalizar';
  static const walkaroundSection = 'Vuelta al coche';
  static const videoProcessing = 'Procesando vídeo...';
  static const videoNotRecorded = 'Sin vídeo';
  static const videoFailedUpload = 'El vídeo no se ha podido procesar';
  static const walkaroundManualNote =
      'Anota los daños a mano en la hoja del taller.';
  static const noDamagesFound = 'No se han detectado daños';
  static const damagesTitle = 'Daños detectados';
  static const uploadsPending =
      'Aún hay envíos en curso. Espera antes de finalizar.';
  static const manualSaveFailed =
      'No se ha podido guardar. Revisa la conexión.';
  static const damageUpdateFailed = 'No se ha podido actualizar el daño.';

  static String tyresComplete(int n) => '$n de 4 neumáticos completos';

  static String toVerify(int n) =>
      n == 1 ? '1 por verificar' : '$n por verificar';

  static String uploadsInFlight(int n) =>
      n == 1 ? '1 envío en curso' : '$n envíos en curso';

  static String uploadsFailed(int n) =>
      n == 1 ? '1 envío fallido' : '$n envíos fallidos';

  // Capture review fixes (leave dialog, cut video, short labels)
  static const leaveTitle = '¿Salir de la inspección?';
  static const leaveBody =
      'Las fotos ya enviadas se conservan. Podrás continuar la inspección más tarde.';
  static const leaveStay = 'Seguir aquí';
  static const leaveExit = 'Salir';
  static const stopRecordingFirst = 'Para la grabación antes de salir.';
  static const inProgressTitle = 'Ya hay una inspección en curso';
  static const inProgressBody =
      'Si empiezas una nueva se perderán las fotos de la inspección actual.';
  static const inProgressNew = 'Empezar nueva';
  static const posFlShort = 'DI';
  static const posFrShort = 'DD';
  static const posRlShort = 'TI';
  static const posRrShort = 'TD';
  static const videoCutTitle = 'Vídeo cortado';
  static const videoCutRepeat = 'Repetir';
  static const videoCutKeep = 'Mantener';

  static String videoCutBody(int seconds) =>
      'El vídeo se ha cortado a los $seconds s. ¿Quieres repetirlo?';

  // Queue timeouts and review fixes (M1 review round 2)
  static const jobTimeout =
      'El servidor tarda demasiado en responder. Pulsa Reintentar.';
  static const jobUnknown =
      'No se pudo conocer el estado del análisis. Pulsa Reintentar.';
  static const videoStillProcessing =
      'El vídeo aún se está procesando. Puedes finalizar y los daños aparecerán más tarde.';
  static const videoCaptureFailed =
      'No se pudo guardar el vídeo. Vuelve a grabarlo.';

  static const micDeniedForVideo =
      'Para grabar el vídeo, Android pide el permiso de micrófono. No se graba sonido: '
      'el vídeo queda en silencio. Actívalo y vuelve a intentarlo.';

  // Customer report screen (M2 L4). Report texts themselves come localised from the server.
  static const reportScreenTitle = 'Informe para el cliente';
  static const reportLangEs = 'Español';
  static const reportLangCa = 'Català';
  static const reportLoading = 'Preparando el informe...';
  static const reportNotFound =
      'No se encontró la inspección en el servidor. Pulsa Reintentar o vuelve a empezar.';
  static const reportSharePdf = 'Compartir PDF';
  static const downloadPdf = 'Descargar PDF';
  static const pdfSaved = 'PDF guardado';
  static const pdfSaveFailed = 'No se pudo guardar el PDF';
  static const reportPreparingPdf = 'Preparando PDF...';
  static const reportShareFailed =
      'No se pudo compartir el PDF. Pulsa Compartir PDF para reintentar.';
  static const reportNewInspection = 'Nueva inspección';

  // Intake sheet and signature (M2 L5). Sheet texts themselves come from the server.
  static const intakeTitle = 'Hoja de recepción';
  static const intakeEntryCard = 'Hoja de recepción y firma';
  static const intakeEntryHint =
      'Desperfectos detectados en la vuelta al coche y conformidad del cliente.';
  static const intakeLoading = 'Preparando la hoja...';
  static const intakeProcessing = 'El vídeo aún se está procesando.';
  static const intakeUnusable =
      'No se pudo analizar el vídeo. Añada los desperfectos a mano o repita el vídeo.';
  static const intakeNotFound =
      'No se encontró la inspección en el servidor. Pulsa Reintentar o vuelve a empezar.';
  static const intakeNoDamages = 'Sin desperfectos registrados.';
  static const sheetChanged =
      'La lista de desperfectos ha cambiado. Revísela con el cliente y vuelva a firmar.';
  static const intakeImageMissing = 'Imagen no disponible';
  static const intakeConfirmed = 'Confirmado';
  static const intakePending = 'Pendiente de verificar';
  static const intakeStale = 'La lista cambió: hay que volver a firmar';
  static const intakeUnsigned = 'Pendiente de firma';
  static String intakeSigned(String? at) =>
      at == null || at.isEmpty ? 'Firmada' : 'Firmada el $at';
  static String intakeCounts(
    int total,
    int confirmed,
    int pending,
    int discarded,
  ) =>
      '$total ${total == 1 ? 'desperfecto' : 'desperfectos'}: '
      '$confirmed ${confirmed == 1 ? 'confirmado' : 'confirmados'} · '
      '$pending ${pending == 1 ? 'pendiente' : 'pendientes'} · '
      '$discarded ${discarded == 1 ? 'descartado' : 'descartados'}';
  static const intakeTick1 =
      'Estoy conforme con el estado del vehículo descrito en esta hoja.';
  static const intakeTick2 =
      'Entiendo que los puntos «Pendiente de verificar» se comprobarán en persona antes de darlos por confirmados.';
  static const intakeTickRequired = 'Marque la conformidad para firmar';
  static const intakeCustomerName = 'Nombre del cliente (opcional)';
  static const intakeReceptionist = 'Atendido por (opcional)';
  static const intakeObservations = 'Observaciones (opcional)';
  static const intakeSign = 'Firmar';
  static const intakeSignAgain = 'Firmar de nuevo';
  static const intakeSharePdf = 'Compartir PDF';
  static const intakePreparingPdf = 'Preparando PDF...';
  static const intakeBackToReport = 'Volver al informe';
  static const intakeShareFailed =
      'No se pudo compartir el PDF. Pulsa Compartir PDF para reintentar.';
  static const intakeNameMaxChars = 80;
  static const intakeObservationsMaxChars = 300;

  static const signTitle = 'Firma del cliente';
  static const signHint = 'Firme con el dedo en el recuadro';
  static const signClear = 'Borrar';
  static const signAccept = 'Aceptar firma';
  static const signSaving = 'Guardando la firma…';
  static const signSaved = 'Firma guardada';
  static const signFailed = 'No se pudo guardar la firma. Inténtelo de nuevo.';
  static const signEmpty =
      'La firma está vacía. Firme con el dedo en el recuadro.';
  static const signInvalid =
      'La firma no es válida. Bórrela y vuelva a firmar.';
  static const signTooBig =
      'La firma es demasiado grande. Bórrela y firme de nuevo.';
  static const signPendingNotAccepted =
      'Marque también la casilla de los puntos pendientes de verificar.';
  static const signTooLong = 'Alguno de los textos es demasiado largo.';

  // Review screen shortcut
  static const reviewOpenIntake = 'Hoja de recepción';

  // Guided capture (M3, D-034)
  static const markPending = 'pendiente';
  static const guideSidewall = 'Encuadra la medida y el DOT del flanco';
  static const guideTread = 'Banda de lado a lado, dentro del marco';
  static const kindTreadShort = 'Banda';
  static const zoneInnerShort = 'INT';
  static const zoneCentreShort = 'CENTRO';
  static const zoneOuterShort = 'EXT';
  static const tapWheelHint = 'Toca una rueda para cambiar';
  static const eyebrowTyres = 'NEUMÁTICOS';
  static const eyebrowWalkaround = 'VUELTA AL COCHE';
  static const torchOn = 'Encender linterna';
  static const torchOff = 'Apagar linterna';
  static const slotFull = 'Máximo 3 fotos en este paso';
  static const allTyresDone = 'Neumáticos listos';
  static const allTyresDoneBody =
      'Puedes repetir cualquier foto tocando su rueda, o seguir con el vídeo.';
  static const walkaroundStepHint =
      'A 1–2 m del coche, sin prisa, vuelta completa';
  static const walkaroundRecordingHint =
      'Sigue caminando: el anillo marca el tiempo';
  static const walkaroundLapDone = 'Vuelta completa: ya puedes parar';
  static const walkaroundTips = [
    'Empieza por el frontal',
    'Camina despacio a 1–2 m',
    'Coche entero en pantalla',
  ];
  // Review: what to do next
  static const nextFailed = 'Hay envíos fallidos: reinténtalos o introduce los datos a mano.';
  static const nextProcessing = 'Procesando: puedes ir revisando lo que ya ha llegado.';
  static const nextDone = 'Todo revisado: ya puedes finalizar y ver el informe.';

  static String nextVerify(int n) => n == 1
      ? 'Revisa el punto marcado en naranja: corrígelo o confírmalo con un toque.'
      : 'Revisa los $n puntos marcados en naranja: corrígelos o confírmalos con un toque.';

  // Check-in vs check-out (L5 extra)
  static const diffOpen = 'Comparar con la inspección anterior';
  static const diffTitle = 'Entrada vs salida';
  static const diffSubtitle = 'Daños comparados con la vuelta al coche de la inspección anterior.';
  static const diffNew = 'Nuevos desde la entrada';
  static const diffMatched = 'Ya estaban en la entrada';
  static const diffNotSeen = 'No vistos ahora';
  static const diffNoneNew = 'Ningún daño nuevo detectado';
  static const diffNotComparable =
      'No se puede comparar: una de las dos vueltas no tiene un resultado válido.';
  static const diffHint = 'Revisa cada daño nuevo con el cliente antes de entregar el coche.';
  static const diffLoadFailed = 'No se ha podido cargar la comparación.';
  static const qualityRetake = 'Repetir foto';
  static const qualityKeep = 'Usar igualmente';

  static String stepOf(int n, int total) => 'PASO $n DE $total';

  static String tyreDone(String name) => '$name lista';

  static String tyreDoneNext(String name, String next) =>
      '$name lista · Siguiente: $next';

  static String savedNext(String kind, String? nextKind, {bool feminine = false}) {
    final saved = feminine ? 'guardada' : 'guardado';
    return nextKind == null ? '$kind $saved' : '$kind $saved · Ahora: $nextKind';
  }

  static String qualityTitle(String? reason) => switch (reason) {
    'blurry' => 'La foto parece movida',
    'dark' => 'Hay muy poca luz',
    'glare' => 'Hay un reflejo fuerte',
    _ => 'La foto no es válida',
  };

  static String qualityHint(String? reason) => switch (reason) {
    'blurry' =>
      'Apoya el codo y mantén el móvil quieto un momento al disparar.',
    'dark' => 'Enciende la linterna o acerca el móvil a la luz.',
    'glare' => 'Cambia un poco el ángulo para evitar el brillo.',
    _ => 'Repítela para que el sistema pueda leerla.',
  };

  // ==== UI v2: capture + video (agent C) ====
  static const camClose = 'Salir';
  static const camNext = 'Siguiente';
  static const camNextNeedPhoto = 'Haz 1 foto';
  static const camNextVideo = 'Vídeo 360°';
  static const camPosFlNext = 'Del. izq.';
  static const camPosFrNext = 'Del. der.';
  static const camPosRlNext = 'Tras. izq.';
  static const camPosRrNext = 'Tras. der.';
  static const camTrayEmpty = 'Pulsa el disparador';
  static const camPhotosAllDone =
      'Todas las fotos hechas · toca una rueda para cambiar';
  static const camCarMapLabel = 'Coche visto desde arriba';
  static const camWalkRingLabel = 'Progreso de la vuelta';
  static const camVideoChip = 'Vídeo 360°';
  static const camReview = 'Revisar';
  static const camReviewAfterLap = 'Tras 1 vuelta';
  static const camReviewReady = 'Vídeo listo';

  static String camPhotosLeftTap(int count) =>
      '${photosLeft(count)} · toca una rueda para cambiar';

  static String camTrayMore(int count) =>
      '${shotsOfSlot(count)}. Otra con el disparador';

  // ==== UI v2: review + connection + vehicle (agent V) ====
  static const skipShort = 'Saltar';
  static const vehicleHeadline = '¿Qué coche entra?';
  static const plateHint = '0000 BBB';
  static const allSent = 'Todo enviado';
  static const bodyworkSection = 'Carrocería';
  static const bodyworkSub =
      'Detectado en el vídeo. Confirma lo que ves en el coche.';
  static const finalizeAndReport = 'Finalizar y ver informe';
  static const reviewSheetShort = 'Hoja';
  static const diffLinkTitle = 'Comparar con la entrada';
  static const diffLinkSub = 'Qué daños son nuevos desde la inspección anterior';
  static const sizeUnread = 'Medida sin leer';
  static const checkReading = 'Comprueba esta lectura.';
  static const checkDepth = 'Comprueba la profundidad.';
  static const showDetails = 'Ver detalles';
  static const hideDetails = 'Ocultar detalles';
  static const photoMissing = 'Sin imagen';
  static String videoAt(String time) => 'vídeo $time';
  static const loadingTitle = 'Leyendo los neumáticos';
  static const loadingSteps = [
    'Subiendo fotos y vídeo',
    'Leyendo el código del flanco',
    'Midiendo el dibujo',
    'Revisando la carrocería',
    'Preparando la revisión',
  ];

  // ==== UI v2: report + intake + signature + diff (agent R) ====
  static const brandLogoLabel = 'RODI Motor Services';

  // Report (customer)
  static const reportLangEsShort = 'ES';
  static const reportLangCaShort = 'CA';
  static const reportLoadingTitle = 'Preparando el informe';
  static const reportErrorTitle = 'No se pudo preparar el informe';
  static const reportRecommended = 'Recomendado en esta visita';
  static const reportDepthTitle = 'Dibujo que queda en cada rueda';
  static const reportDepthSub =
      'Cuanto más llena la rueda, más dibujo. Uno nuevo tiene unos 8 mm.';
  static const reportMapLabel =
      'Plano del coche con la profundidad de cada neumático';
  static const reportFront = 'DELANTE';
  static const reportTyresTitle = 'Rueda por rueda';
  static const reportBodyTitle = 'Carrocería';
  static String reportBodyCount(int n) => n == 1
      ? 'Carrocería: 1 marca al recibirlo'
      : 'Carrocería: $n marcas al recibirlo';
  static const reportLinkSubUnsigned =
      'Fotos de cada marca · pendiente de firma';
  static const reportLinkSubSigned = 'Fotos de cada marca · firmada';
  static const reportExpandTyre = 'Ver el detalle de esta rueda';
  static const reportCollapseTyre = 'Ocultar el detalle de esta rueda';
  static const reportNotMeasured = 'Sin medir';

  // Depth gauge
  static const gaugeFront = 'Delanteras';
  static const gaugeRear = 'Traseras';
  static const gaugeIllegal = 'Ilegal';
  static const gaugeChange = 'Cambiar';
  static const gaugePlan = 'Planificar';
  static const gaugeOk = 'Correcto';
  static const gaugeIllegalRange = 'menos de 1,6 mm';
  static const gaugeChangeRange = '1,6 a 3 mm';
  static const gaugePlanRange = '3 a 4 mm';
  static const gaugeOkRange = '4 mm o más';
  static const gaugeLabel = 'Escala de 0 a 8 milímetros de dibujo';

  // Tread profile
  static const zoneInner = 'Interior';
  static const zoneCentre = 'Centro';
  static const zoneOuter = 'Exterior';
  static const zoneMin = 'Mínimo';
  static const profileNew = 'nuevo 8';
  static const profileLegal = 'legal 1,6';
  static const profileLabel = 'Corte del dibujo del neumático';

  // Sidewall code under each part
  static const codeWidthUnit = 'mm de ancho';
  static const codeProfileUnit = '% de alto';
  static const codeRimUnit = 'pulgadas';
  static const codeLoadWord = 'carga';
  static const codeSpeedWord = 'velocidad';
  static String codeKg(int kg) => '$kg kg';
  static String codeKmh(int kmh) => '$kmh km/h';

  // Age
  static const ageUnitOne = 'año';
  static const ageUnitMany = 'años';
  static String ageMadeIn(int week, int year, String dot) =>
      'Fabricado en la semana $week de $year (DOT $dot).';
  static const ageAdviceTitle = 'Más de 6 años:';
  static const ageAdviceBody =
      ' la goma se endurece aunque quede dibujo. Conviene revisarlo.';

  // Damage plan
  static const planFront = 'DELANTE →';
  static String planLabel(int n) => n == 1
      ? 'Plano del coche con 1 desperfecto'
      : 'Plano del coche con $n desperfectos';
  static const planLabelNone = 'Plano del coche sin desperfectos marcados';

  // Intake sheet
  static const intakeHeadline = 'Estado de entrada';
  static const intakeLoadingTitle = 'Preparando la hoja';
  static const intakeErrorTitle = 'No se pudo abrir la hoja';
  static const intakeDataTitle = 'Datos y conformidad';
  static const intakeObservationsHint =
      'Ej.: el cliente avisa de un ruido al frenar';
  static const intakeSharePdfShort = 'Compartir PDF';
  static const intakeNoDamagesTitle = 'Sin desperfectos';

  // Signature
  static String signSummary(String? customer, String? plate, int damages) =>
      [
        if (customer != null && customer.isNotEmpty) customer,
        if (plate != null && plate.isNotEmpty) plate,
        damages == 1 ? '1 desperfecto anotado' : '$damages desperfectos anotados',
      ].join(' · ');
  static const signHere = 'Firme aquí';
  static const signAreaLabel = 'Recuadro para la firma del cliente';

  // Check-in vs check-out
  static const diffLoading = 'Comparando las dos vueltas';
  static const diffErrorTitle = 'No se pudo comparar';
  static const diffNone = 'Ninguno.';
  static const diffChipNew = 'Nuevo';
  static const diffChipSame = 'Igual';
  static const diffChipNotSeen = 'No visto';
  static String diffHeadline(int newCount) => switch (newCount) {
    0 => diffNoneNew,
    1 => '1 daño nuevo desde la entrada',
    _ => '$newCount daños nuevos desde la entrada',
  };
}
