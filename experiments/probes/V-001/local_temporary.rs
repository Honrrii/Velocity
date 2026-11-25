#[no_mangle]
pub fn g(a: &[f32], c: &mut [f32]) {
    let b: Vec<f32> = a.iter().map(|x| x * 2.0).collect();
    for (ci, bi) in c.iter_mut().zip(&b) { *ci = bi + 1.0; }
}
#[no_mangle]
pub fn g_fused(a: &[f32], c: &mut [f32]) {
    for (ci, ai) in c.iter_mut().zip(a) { *ci = ai * 2.0 + 1.0; }
}
