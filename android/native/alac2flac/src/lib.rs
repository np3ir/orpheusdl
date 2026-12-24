//! ALAC in an .m4a to FLAC, sample by sample. One function, called from alac.py.
use std::ffi::{c_char, c_int, CStr};
use std::fs::File;
use std::panic::{catch_unwind, AssertUnwindSafe};

use libflac_sys::*;
use symphonia::core::audio::{AudioBufferRef, Signal};
use symphonia::core::codecs::{DecoderOptions, CODEC_TYPE_ALAC};
use symphonia::core::errors::Error;
use symphonia::core::formats::FormatOptions;
use symphonia::core::io::MediaSourceStream;
use symphonia::core::meta::MetadataOptions;
use symphonia::core::probe::Hint;

type Outcome<T> = Result<T, String>;

struct Encoder(*mut FLAC__StreamEncoder);

impl Encoder {
    fn new(target: &CStr, channels: u32, bits: u32, rate: u32, frames: u64) -> Outcome<Self> {
        unsafe {
            let encoder = Self(FLAC__stream_encoder_new());
            if encoder.0.is_null() {
                return Err("no memory".into());
            }
            let e = encoder.0;
            let set = FLAC__stream_encoder_set_channels(e, channels) != 0
                && FLAC__stream_encoder_set_bits_per_sample(e, bits) != 0
                && FLAC__stream_encoder_set_sample_rate(e, rate) != 0
                && FLAC__stream_encoder_set_compression_level(e, 5) != 0
                && FLAC__stream_encoder_set_total_samples_estimate(e, frames) != 0
                && FLAC__stream_encoder_set_verify(e, 1) != 0;
            if !set || FLAC__stream_encoder_init_file(e, target.as_ptr(), None, std::ptr::null_mut()) != 0 {
                return Err("the FLAC could not be started".into());
            }
            Ok(encoder)
        }
    }

    fn write(&mut self, channels: &[Vec<i32>]) -> Outcome<()> {
        let planes: Vec<*const i32> = channels.iter().map(|c| c.as_ptr()).collect();
        let done = unsafe { FLAC__stream_encoder_process(self.0, planes.as_ptr(), channels[0].len() as u32) };
        if done == 0 { Err("the FLAC could not be written".into()) } else { Ok(()) }
    }

    fn finish(self) -> Outcome<()> {
        if unsafe { FLAC__stream_encoder_finish(self.0) } == 0 { Err("the FLAC could not be finished".into()) } else { Ok(()) }
    }
}

impl Drop for Encoder {
    fn drop(&mut self) {
        unsafe { FLAC__stream_encoder_delete(self.0) }
    }
}

fn convert(source: &CStr, target: &CStr) -> Outcome<()> {
    let say = |what: &str, e: Error| format!("{what}: {e}");
    let file = File::open(source.to_str().map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
    let mut format = symphonia::default::get_probe()
        .format(&Hint::new(), MediaSourceStream::new(Box::new(file), Default::default()),
                &FormatOptions::default(), &MetadataOptions::default())
        .map_err(|e| say("not an MP4", e))?
        .format;
    let track = format.tracks().iter().find(|t| t.codec_params.codec == CODEC_TYPE_ALAC).ok_or("no ALAC inside")?;
    let (id, params) = (track.id, track.codec_params.clone());
    let cookie = params.extra_data.as_deref().filter(|c| c.len() >= 24).ok_or("no description of the music")?;
    let (bits, planes) = (u32::from(cookie[5]), usize::from(cookie[9]));
    let rate = u32::from_be_bytes([cookie[20], cookie[21], cookie[22], cookie[23]]);
    // The length comes in the time units of the file, which are nearly always the samples.
    let unit = params.time_base.ok_or("no time units")?;
    let promised = params.n_frames.map(|n| (u128::from(n) * u128::from(rate) * u128::from(unit.numer) / u128::from(unit.denom)) as u64)
        .filter(|n| *n > 0).ok_or("no length")?;
    let mut decoder = symphonia::default::get_codecs()
        .make(&params, &DecoderOptions::default())
        .map_err(|e| say("no decoder", e))?;
    let mut encoder = Encoder::new(target, planes as u32, bits, rate, promised)?;
    let mut frames = 0u64;
    loop {
        let packet = match format.next_packet() {
            Ok(packet) => packet,
            // Also how a cut file ends: the count below tells one from the other.
            Err(Error::IoError(e)) if e.kind() == std::io::ErrorKind::UnexpectedEof => break,
            Err(e) => return Err(say("the music cannot be read", e)),
        };
        if packet.track_id() != id {
            continue;
        }
        let AudioBufferRef::S32(music) = decoder.decode(&packet).map_err(|e| say("damaged music", e))? else {
            return Err("unexpected samples".into());
        };
        if music.spec().channels.count() != planes {
            return Err("the number of channels changed".into());
        }
        // Symphonia aligns the samples to 32 bits.
        let samples: Vec<Vec<i32>> = (0..planes).map(|c| music.chan(c).iter().map(|s| s >> (32 - bits)).collect()).collect();
        if !samples[0].is_empty() {
            encoder.write(&samples)?;
        }
        frames += samples[0].len() as u64;
    }
    if frames != promised {
        return Err(format!("{frames} samples instead of {promised}"));
    }
    encoder.finish()
}

/// 0 when the FLAC is complete. Otherwise `why` says what happened.
/// # Safety
/// `source` and `target` are C strings, and `why` has room for `size` bytes.
#[no_mangle]
pub unsafe extern "C" fn alac2flac(source: *const c_char, target: *const c_char, why: *mut c_char, size: usize) -> c_int {
    let (source, target) = (CStr::from_ptr(source), CStr::from_ptr(target));
    let problem = match catch_unwind(AssertUnwindSafe(|| convert(source, target))) {
        Ok(Ok(())) => return 0,
        Ok(Err(problem)) => problem,
        Err(_) => "the converter failed".into(),
    };
    if size > 0 {
        let text = &problem.as_bytes()[..problem.len().min(size - 1)];
        std::ptr::copy_nonoverlapping(text.as_ptr(), why.cast(), text.len());
        *why.add(text.len()) = 0;
    }
    1
}
