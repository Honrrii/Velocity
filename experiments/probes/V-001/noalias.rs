#[no_mangle]
pub fn axpy(y: &mut [f32], x: &[f32], a: f32) { for (yi, xi) in y.iter_mut().zip(x) { *yi += a * *xi; } }
