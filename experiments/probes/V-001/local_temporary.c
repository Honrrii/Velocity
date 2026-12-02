#include <stdlib.h>
void g(const float *restrict a, float *restrict c, int n){
  float *b = malloc((size_t)n * sizeof *b);   /* function-local temporary */
  for (int i=0;i<n;i++) b[i]=a[i]*2.0f;
  for (int i=0;i<n;i++) c[i]=b[i]+1.0f;
  free(b);
}
