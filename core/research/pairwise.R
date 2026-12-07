# Fixed analysis entrypoint. Inputs are validated and snapshotted by Django.
args <- commandArgs(trailingOnly=TRUE)
if (length(args) != 2) stop('Expected input JSON and output directory')
if (!requireNamespace('metafor', quietly=TRUE) || !requireNamespace('jsonlite', quietly=TRUE))
  stop('Install metafor and jsonlite before running analyses')
p <- jsonlite::fromJSON(args[1], simplifyVector=FALSE)
out <- args[2]
cfg <- p$config
allowed <- c('RR','OR','HR','MD','SMD')
if (!(cfg$effect_type %in% allowed) || !(cfg$model %in% c('FE','DL','REML')) ||
    !(cfg$test %in% c('z','knha'))) stop('Invalid analysis plan')
effects <- lapply(p$rows, function(row) {
  d <- row$data
  if (d$kind == 'estimate') {
    ratio <- cfg$effect_type %in% c('RR','OR','HR')
    y <- if(ratio) log(d$estimate) else d$estimate
    lo <- if(ratio) log(d$ci_lower) else d$ci_lower
    hi <- if(ratio) log(d$ci_upper) else d$ci_upper
    v <- ((hi-lo)/(2*qnorm(.975)))^2
  } else if (d$kind == 'binary') {
    cells <- c(d$events_t, d$total_t-d$events_t, d$events_c, d$total_c-d$events_c)
    if (any(cells==0) && cfg$zero_policy == 'reject') stop('Zero cells require an explicit correction plan')
    e <- metafor::escalc(measure=cfg$effect_type, ai=d$events_t, n1i=d$total_t,
      ci=d$events_c, n2i=d$total_c, add=if(cfg$zero_policy=='half_only0') .5 else 0, to='only0')
    y <- e$yi; v <- e$vi
  } else {
    e <- metafor::escalc(measure=cfg$effect_type, m1i=d$mean_t, sd1i=d$sd_t, n1i=d$n_t,
      m2i=d$mean_c, sd2i=d$sd_c, n2i=d$n_c)
    y <- e$yi; v <- e$vi
  }
  if (!is.finite(y) || !is.finite(v) || v<=0) stop('Effect not estimable')
  data.frame(id=row$id,study_id=row$study_id,yi=y,vi=v)
})
d <- do.call(rbind, effects)
fit <- metafor::rma.uni(yi=d$yi, vi=d$vi, method=cfg$model, test=cfg$test, slab=d$study_id)
ratio <- cfg$effect_type %in% c('RR','OR','HR')
tr <- if(ratio) exp else identity
pred <- predict(fit)
d$estimate <- tr(d$yi)
d$ci_lower <- tr(d$yi-qnorm(.975)*sqrt(d$vi))
d$ci_upper <- tr(d$yi+qnorm(.975)*sqrt(d$vi))
d$weight_percent <- as.numeric(weights(fit))
warnings <- character()
if (nrow(d)<10) warnings <- c(warnings,'Fewer than 10 studies: funnel asymmetry tests are not performed.')
if (cfg$test=='knha' && nrow(d)<3) warnings <- c(warnings,'Knapp-Hartung with two studies may be unstable.')
if (any(vapply(p$rows,function(r) identical(r$data$kind,'binary') &&
  any(c(r$data$events_t,r$data$total_t-r$data$events_t,r$data$events_c,r$data$total_c-r$data$events_c)==0),logical(1))))
  warnings <- c(warnings,paste('Zero cell policy:',cfg$zero_policy))
loo <- list()
if (nrow(d)>=3) {
  loo <- lapply(seq_len(nrow(d)),function(i) {
    x <- tryCatch(metafor::rma.uni(yi=d$yi[-i],vi=d$vi[-i],method=cfg$model,test=cfg$test),error=function(e) NULL)
    if(is.null(x)) return(list(omitted=d$study_id[i],status='not_estimable'))
    list(omitted=d$study_id[i],status='completed',estimate=tr(as.numeric(x$b)),
         ci_lower=tr(x$ci.lb),ci_upper=tr(x$ci.ub))
  })
}
png(file.path(out,'forest.png'),width=1500,height=max(850,250+50*nrow(d)),res=140)
tryCatch(metafor::forest(fit,atransf=if(ratio) exp else NULL,xlab=cfg$effect_type),finally=dev.off())
result <- list(k=fit$k,estimate=tr(as.numeric(fit$b)),ci_lower=tr(fit$ci.lb),ci_upper=tr(fit$ci.ub),
  p_value=fit$pval,Q=fit$QE,Q_p=fit$QEp,I2=fit$I2,tau2=fit$tau2,
  prediction_interval=if(cfg$model!='FE' && nrow(d)>=3) list(lower=tr(pred$pi.lb),upper=tr(pred$pi.ub)) else NULL,
  studies=d,leave_one_out=loo,warnings=warnings,
  engine=list(R=R.version.string,metafor=as.character(utils::packageVersion('metafor')),
              jsonlite=as.character(utils::packageVersion('jsonlite'))))
jsonlite::write_json(result,file.path(out,'result.json'),auto_unbox=TRUE,digits=NA,na='null',null='null')
