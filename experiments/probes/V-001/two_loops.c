void f(float *restrict a, float *restrict b, float *restrict c, int n){
  for (int i=0;i<n;i++) b[i]=a[i]*2.0f;
  for (int i=0;i<n;i++) c[i]=b[i]+1.0f;
}
